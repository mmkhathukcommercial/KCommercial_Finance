import re
from datetime import date
from decimal import Decimal
from secrets import compare_digest, token_urlsafe

from flask import abort, flash, redirect, render_template, request, session, url_for
from mysql.connector import Error

from leave_balances import approved_unpaid_leave
from payroll_invitations import deliver_invitation, invite_employee, register_payroll_invitations
from payroll_ledger import post_payroll_run
from payroll_payments import linked_payroll_banks, payroll_payment_position, record_payroll_payment
from payroll_payslips import finalise_run, link_employee, register_my_payslips, unlink_employee

VIEW = 'view_payroll_drafts'
SETUP = 'edit_payroll_setup'
PREPARE = 'prepare_payroll_drafts'
REVIEW = 'review_payroll_drafts'
LINK = 'link_payroll_employee_account'
FINALISE = 'finalise_payroll_run'
INVITE = 'invite_employees'
POST_LEDGER = 'post_payroll_to_ledger'
PAY = 'record_payroll_payments'
ACTION_PERMISSION = {
    'add_employee': SETUP,
    'update_pay': SETUP,
    'create_run': PREPARE,
    'save_line': PREPARE,
    'review': REVIEW,
    'link_employee': LINK,
    'unlink_employee': LINK,
    'finalise': FINALISE,
    'invite_employee': INVITE,
    'post_ledger': POST_LEDGER,
    'record_payment': PAY,
}
MAX_PAY = Decimal('9999999999999.99')


def company_permissions(cursor, company_id, user_id):
    cursor.execute(
        """
        SELECT DISTINCT p.permission_name
        FROM company_users AS cu
        JOIN user_company_roles AS ucr ON ucr.company_id = cu.company_id AND ucr.user_id = cu.user_id
        JOIN role_permissions AS rp ON rp.role_id = ucr.role_id
        JOIN permissions AS p ON p.permission_id = rp.permission_id
        WHERE cu.company_id = %s AND cu.user_id = %s AND cu.membership_status = 'active'
          AND p.permission_name IN (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (company_id, user_id, VIEW, SETUP, PREPARE, REVIEW, LINK, FINALISE, INVITE, POST_LEDGER, PAY)
    )
    return {row['permission_name'] for row in cursor.fetchall()}


def form_date(form, key):
    raw = form.get(key, '')
    result = date.fromisoformat(raw)
    if result.year < 1000 or result.isoformat() != raw:
        raise ValueError('Enter a valid date.')
    return result


def money(form, key, label, *, default=''):
    raw = form.get(key, default).strip()
    if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', raw):
        raise ValueError(f'Enter {label} as a non-negative amount with up to two decimal places.')
    return Decimal(raw)


def write_employee(cursor, company_id, form, action):
    pay = money(form, 'base_pay', 'base pay')
    if pay <= 0:
        raise ValueError('Base pay must be greater than zero.')
    if action == 'update_pay':
        employee_id = form.get('employee_id', type=int)
        cursor.execute(
            'SELECT employee_id FROM payroll_employees WHERE company_id = %s AND employee_id = %s',
            (company_id, employee_id)
        )
        if not cursor.fetchone():
            abort(404)
        cursor.execute(
            'UPDATE payroll_employees SET base_pay = %s WHERE company_id = %s AND employee_id = %s',
            (pay, company_id, employee_id)
        )
        return 'Base pay saved for future draft lines.'

    number = form.get('employee_number', '').strip()
    name = form.get('employee_name', '').strip()
    if not number or len(number) > 30 or not name or len(name) > 150:
        raise ValueError('Enter an employee number and name within the displayed limits.')
    start = form_date(form, 'start_date')
    cursor.execute(
        'SELECT employee_id FROM payroll_employees WHERE company_id = %s AND employee_number = %s',
        (company_id, number)
    )
    if cursor.fetchone():
        raise ValueError('This employee number is already in use.')
    cursor.execute(
        """
        INSERT INTO payroll_employees (company_id, employee_number, employee_name, start_date, base_pay)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (company_id, number, name, start, pay)
    )
    return 'Employee pay profile added.'


def get_run(cursor, company_id, run_id):
    cursor.execute(
        'SELECT run_id, period_start, period_end, run_status FROM payroll_runs WHERE company_id = %s AND run_id = %s',
        (company_id, run_id)
    )
    run = cursor.fetchone()
    if not run:
        abort(404)
    return run


def create_run(cursor, company_id, form):
    start = form_date(form, 'period_start')
    end = form_date(form, 'period_end')
    if start > end:
        raise ValueError('The period end must be on or after the period start.')
    cursor.execute(
        """
        SELECT run_id FROM payroll_runs
        WHERE company_id = %s AND period_start <= %s AND period_end >= %s LIMIT 1
        """,
        (company_id, end, start)
    )
    if cursor.fetchone():
        raise ValueError('A pay run already covers part or all of this period.')
    cursor.execute(
        'INSERT INTO payroll_runs (company_id, period_start, period_end) VALUES (%s, %s, %s)',
        (company_id, start, end)
    )
    return cursor.lastrowid


def save_line(cursor, company_id, run, form):
    employee_id = form.get('employee_id', type=int)
    extras = money(form, 'extra_pay', 'extra pay')
    unpaid = money(form, 'unpaid_leave_amount', 'unpaid leave reduction', default='0')
    deductions = money(form, 'manual_deductions', 'manual deductions')
    run_id = run['run_id']
    cursor.execute(
        """
        SELECT base_pay FROM payroll_run_lines
        WHERE company_id = %s AND run_id = %s AND employee_id = %s
        """,
        (company_id, run_id, employee_id)
    )
    existing = cursor.fetchone()
    if existing:
        if 'unpaid_leave_amount' not in form:
            raise ValueError('Reload the pay-line editor before saving an existing line.')
        base = existing['base_pay']
    else:
        cursor.execute(
            """
            SELECT employee_number, employee_name, start_date, base_pay FROM payroll_employees
            WHERE company_id = %s AND employee_id = %s
            """,
            (company_id, employee_id)
        )
        employee = cursor.fetchone()
        if not employee:
            abort(404)
        if employee['start_date'] > run['period_start']:
            raise ValueError('This draft supports full-period employees only.')
        base = employee['base_pay']

    gross = base + extras - unpaid
    if unpaid > base or not 0 < gross <= MAX_PAY or deductions > gross:
        raise ValueError('Check the unpaid leave adjustment, gross pay and deductions.')
    if unpaid and not approved_unpaid_leave(cursor, company_id, run, employee_id):
        raise ValueError('An unpaid leave reduction requires approved unpaid leave in this pay period.')
    if existing:
        cursor.execute(
            """
            UPDATE payroll_run_lines SET extra_pay = %s, manual_deductions = %s, unpaid_leave_amount = %s
            WHERE company_id = %s AND run_id = %s AND employee_id = %s
            """,
            (extras, deductions, unpaid, company_id, run_id, employee_id)
        )
    else:
        cursor.execute(
            """
            INSERT INTO payroll_run_lines (company_id, run_id, employee_id, employee_number,
                                           employee_name, base_pay, extra_pay, manual_deductions, unpaid_leave_amount)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (company_id, run_id, employee_id, employee['employee_number'], employee['employee_name'],
             base, extras, deductions, unpaid)
        )


def review_run(cursor, company_id, run_id, user_id):
    cursor.execute(
        'SELECT 1 FROM payroll_run_lines WHERE company_id = %s AND run_id = %s LIMIT 1',
        (company_id, run_id)
    )
    if not cursor.fetchone():
        raise ValueError('Add at least one employee before marking the draft reviewed.')
    cursor.execute(
        """
        UPDATE payroll_runs SET run_status = 'reviewed', reviewed_by_user_id = %s,
            reviewed_at = CURRENT_TIMESTAMP
        WHERE company_id = %s AND run_id = %s AND run_status = 'draft'
        """,
        (user_id, company_id, run_id)
    )


def page_records(cursor, company_id, run_id, permissions):
    employees = []
    if SETUP in permissions:
        cursor.execute(
            """
            SELECT employee_id, employee_number, employee_name, start_date, base_pay
            FROM payroll_employees WHERE company_id = %s ORDER BY employee_number
            """,
            (company_id,)
        )
        employees = cursor.fetchall()
    cursor.execute(
        """
        SELECT run_id, period_start, period_end, run_status FROM payroll_runs
        WHERE company_id = %s ORDER BY period_end DESC
        """,
        (company_id,)
    )
    runs = cursor.fetchall()
    run = get_run(cursor, company_id, run_id) if run_id is not None else None
    eligible_employees = []
    unpaid_leave = []
    lines = []
    if run:
        if PREPARE in permissions and run['run_status'] == 'draft':
            cursor.execute(
                """
                SELECT employee_id, employee_number, employee_name FROM payroll_employees
                WHERE company_id = %s AND start_date <= %s ORDER BY employee_number
                """,
                (company_id, run['period_start'])
            )
            eligible_employees = cursor.fetchall()
            unpaid_leave = approved_unpaid_leave(cursor, company_id, run)
        cursor.execute(
            """
            SELECT employee_id, employee_number, employee_name, base_pay, extra_pay, manual_deductions, unpaid_leave_amount,
                   base_pay + extra_pay - unpaid_leave_amount AS gross_pay,
                   base_pay + extra_pay - unpaid_leave_amount - manual_deductions AS draft_net
            FROM payroll_run_lines WHERE company_id = %s AND run_id = %s ORDER BY employee_number
            """,
            (company_id, run_id)
        )
        lines = cursor.fetchall()
    pay_lines_by_employee = {line['employee_id']: line for line in lines}
    ledger_posting = None
    if run and POST_LEDGER in permissions:
        cursor.execute(
            'SELECT journal_entry_id FROM payroll_ledger_postings WHERE company_id = %s AND run_id = %s',
            (company_id, run_id)
        )
        ledger_posting = cursor.fetchone()
    outstanding = None
    payments = []
    banks = []
    if run and run['run_status'] == 'finalised' and PAY in permissions:
        _, outstanding, payments = payroll_payment_position(cursor, company_id, run_id)
        if outstanding is not None and outstanding > 0:
            banks = linked_payroll_banks(cursor, company_id)
    return dict(employees=employees, eligible_employees=eligible_employees, runs=runs,
                run=run, lines=lines, ledger_posting=ledger_posting, unpaid_leave=unpaid_leave,
                outstanding=outstanding, payments=payments, payment_banks=banks,
                pay_lines_by_employee=pay_lines_by_employee)


def register_payroll_drafts(app, connect, active_company, lock_company, period_locked):
    register_my_payslips(app, connect)
    register_payroll_invitations(app, connect, lock_company)

    @app.route('/payroll/drafts', methods=['GET', 'POST'])
    def payroll_drafts():
        user_id = session.get('user_id')
        if not user_id:
            return redirect(url_for('login'))

        posting = request.method == 'POST'
        connection = cursor = None
        delivery = None
        run_id = request.args.get('run_id', type=int)
        try:
            connection = connect()
            if posting:
                connection.start_transaction(isolation_level='READ COMMITTED')
            cursor = connection.cursor(dictionary=True)
            company = active_company(cursor, user_id)
            if not company:
                abort(403)
            company_id = company['company_id']
            permissions = company_permissions(cursor, company_id, user_id)
            if VIEW not in permissions:
                abort(403)

            if not posting:
                token = session.setdefault('payroll_csrf', token_urlsafe(32))
                return render_template(
                    'payroll_drafts.html', company=company, permissions=permissions,
                    csrf_token=token, today=date.today().isoformat(), **page_records(cursor, company_id, run_id, permissions)
                ), 200, {'Cache-Control': 'no-store'}

            form = request.form
            action = form.get('action')
            required_permission = ACTION_PERMISSION.get(action)
            expected = session.get('payroll_csrf', '')
            if (required_permission not in permissions or not expected
                    or not compare_digest(expected.encode(), form.get('csrf_token', '').encode())
                    or form.get('company_id', type=int) != company_id):
                abort(403)
            if not lock_company(cursor, company_id):
                abort(403)
            if not {VIEW, required_permission} <= company_permissions(cursor, company_id, user_id):
                abort(403)

            if action in {'add_employee', 'update_pay'}:
                message = write_employee(cursor, company_id, form, action)
            elif action == 'invite_employee':
                delivery = invite_employee(cursor, company, user_id, form)
            elif action == 'link_employee':
                link_employee(cursor, company_id, form)
                message = 'Employee login linked for future payslips.'
            elif action == 'unlink_employee':
                unlink_employee(cursor, company_id, form)
                message = 'Employee login unlinked.'
            elif action == 'create_run':
                run_id = create_run(cursor, company_id, form)
                message = 'Payroll draft created.'
            else:
                run_id = form.get('run_id', type=int)
                run = get_run(cursor, company_id, run_id)
                if action == 'record_payment':
                    number = record_payroll_payment(
                        cursor, company_id, run, user_id, form_date(form, 'payment_date'),
                        money(form, 'payment_amount', 'payment amount'),
                        form.get('payment_bank_id', type=int), form.get('payment_reference', '').strip(),
                        period_locked,
                    )
                    message = f'Payroll payment recorded as {number}.'
                elif action == 'post_ledger':
                    _, created = post_payroll_run(cursor, company_id, run, user_id, period_locked)
                    if not created:
                        flash('This run has already been posted to the ledger.', 'success')
                        return redirect(url_for('payroll_drafts', run_id=run_id))
                    message = 'Test payroll posted to the General Ledger.'
                elif action == 'finalise':
                    finalise_run(cursor, company_id, run, user_id)
                    message = 'Run finalised and payslips created.'
                elif run['run_status'] != 'draft':
                    raise ValueError('A reviewed draft can no longer be edited.')
                elif action == 'save_line':
                    save_line(cursor, company_id, run, form)
                    message = 'Draft pay line saved.'
                else:
                    review_run(cursor, company_id, run_id, user_id)
                    message = 'Draft marked reviewed.'

            cursor.execute(
                'INSERT INTO audit_logs (user_id, company_id, action, description) VALUES (%s, %s, %s, %s)',
                (user_id, company_id, f'payroll_{action}', f'Invitation #{delivery[0]}' if delivery else (f'Pay run #{run_id}' if run_id else None))
            )
            connection.commit()
            if delivery is None:
                flash(message, 'success')
        except ValueError as error:
            flash(str(error), 'error')
        except Error:
            app.logger.exception('Payroll draft operation failed')
            return 'Unable to load or update payroll drafts.', 503
        finally:
            if cursor:
                cursor.close()
            if connection and connection.is_connected():
                if connection.in_transaction:
                    connection.rollback()
                connection.close()
        if delivery is not None:
            try:
                flash(deliver_invitation(delivery), 'success')
            except OSError:
                app.logger.warning('Delivery failed for payroll invitation #%s', delivery[0])
                flash('The invitation could not be delivered. Check your mail settings and send a new invitation.', 'error')
        return redirect(url_for('payroll_drafts', run_id=run_id))
