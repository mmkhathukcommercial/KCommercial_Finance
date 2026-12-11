import re
from datetime import date
from secrets import compare_digest, token_urlsafe

from flask import abort, flash, redirect, render_template, request, session, url_for
from mysql.connector import Error

from leave_balances import annual_leave_balance, days_value, grant_annual_leave

TYPES = {'annual': 'Annual leave', 'unpaid': 'Unpaid leave', 'other': 'Other leave'}
PRIVATE = {'Cache-Control': 'no-store'}


def employee_profiles(cursor, user_id):
    cursor.execute(
        """
        SELECT a.company_id, a.employee_id, e.employee_number, e.employee_name, e.start_date,
               u.email, u.phone_number, COALESCE(NULLIF(c.trading_name, ''), c.registered_name) AS company_name
        FROM payroll_employee_accounts AS a
        JOIN payroll_employees AS e ON e.company_id = a.company_id AND e.employee_id = a.employee_id
        JOIN company_users AS cu ON cu.company_id = a.company_id AND cu.user_id = a.user_id
        JOIN companies AS c ON c.company_id = a.company_id
        JOIN users AS u ON u.user_id = a.user_id
        WHERE a.user_id = %s AND cu.membership_status = 'active' AND u.account_status = 'active'
          AND EXISTS (
              SELECT 1 FROM user_company_roles AS ucr JOIN roles AS r ON r.role_id = ucr.role_id
              WHERE ucr.company_id = a.company_id AND ucr.user_id = a.user_id AND r.role_name = 'Employee'
          )
        ORDER BY company_name, a.company_id
        """,
        (user_id,)
    )
    return {profile['company_id']: profile for profile in cursor.fetchall()}


def can_review(cursor, company_id, user_id):
    cursor.execute(
        """
        SELECT 1 FROM company_users AS cu
        JOIN users AS u ON u.user_id = cu.user_id
        JOIN user_company_roles AS ucr ON ucr.company_id = cu.company_id AND ucr.user_id = cu.user_id
        JOIN role_permissions AS rp ON rp.role_id = ucr.role_id
        JOIN permissions AS p ON p.permission_id = rp.permission_id
        WHERE cu.company_id = %s AND cu.user_id = %s AND cu.membership_status = 'active'
          AND u.account_status = 'active' AND p.permission_name = 'review_leave_requests'
        LIMIT 1
        """,
        (company_id, user_id)
    )
    return cursor.fetchone() is not None


def audit(cursor, user_id, company_id, action, leave_id=None):
    cursor.execute(
        'INSERT INTO audit_logs (user_id, company_id, action, description) VALUES (%s, %s, %s, %s)',
        (user_id, company_id, action, f'Leave request #{leave_id}' if leave_id else None)
    )


def submit_leave(cursor, profile, user_id, form):
    leave_type = form.get('leave_type')
    try:
        start = date.fromisoformat(form.get('start_date', ''))
        end = date.fromisoformat(form.get('end_date', ''))
    except ValueError:
        raise ValueError('Enter valid leave dates.') from None
    if leave_type not in TYPES or start < profile['start_date'] or end < start:
        raise ValueError('Select a leave type and dates on or after your employment start date.')

    company_id, employee_id = profile['company_id'], profile['employee_id']
    cursor.execute(
        """
        SELECT 1 FROM employee_leave_requests
        WHERE company_id = %s AND employee_id = %s AND request_status IN ('pending', 'approved')
          AND start_date <= %s AND end_date >= %s LIMIT 1
        """,
        (company_id, employee_id, end, start)
    )
    if cursor.fetchone():
        raise ValueError('These dates overlap a pending or approved leave request.')
    cursor.execute(
        """
        INSERT INTO employee_leave_requests (company_id, employee_id, requested_by_user_id,
                                             leave_type, start_date, end_date)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (company_id, employee_id, user_id, leave_type, start, end)
    )
    return cursor.lastrowid


def review_leave(cursor, company_id, user_id, leave_id, decision, days_text):
    if decision not in {'approved', 'declined'}:
        raise ValueError('Choose whether to approve or decline the request.')
    cursor.execute(
        """
        SELECT employee_id, leave_type, start_date, end_date FROM employee_leave_requests
        WHERE company_id = %s AND leave_id = %s AND request_status = 'pending'
          AND requested_by_user_id <> %s
        """,
        (company_id, leave_id, user_id)
    )
    row = cursor.fetchone()
    if not row:
        raise ValueError('This request is unavailable for your review.')
    charged_days = None
    if decision == 'approved' and row['leave_type'] == 'annual':
        charged_days = days_value(days_text)
        if charged_days > (row['end_date'] - row['start_date']).days + 1:
            raise ValueError('Charged days cannot exceed the requested date range.')
        if charged_days > annual_leave_balance(cursor, company_id, row['employee_id']):
            raise ValueError('The employee has insufficient annual leave balance.')
    cursor.execute(
        """
        UPDATE employee_leave_requests SET request_status = %s, reviewed_by_user_id = %s,
             charged_days = %s, decided_at = UTC_TIMESTAMP()
        WHERE company_id = %s AND leave_id = %s AND request_status = 'pending'
          AND requested_by_user_id <> %s
        """,
        (decision, user_id, charged_days, company_id, leave_id, user_id)
    )
    if cursor.rowcount != 1:
        raise ValueError('This request is unavailable for your review.')


def verify_form(token_key):
    expected = session.get(token_key, '')
    supplied = request.form.get('csrf_token', '')
    if not expected or not compare_digest(expected.encode(), supplied.encode()):
        abort(403)


def register_employee_self_service(app, connect, active_company, lock_company):
    @app.route('/employee/self-service', methods=['GET', 'POST'])
    def employee_self_service():
        user_id = session.get('user_id')
        if not user_id:
            return redirect(url_for('login'))

        posting = request.method == 'POST'
        company_id = (request.form if posting else request.args).get('company_id', type=int)
        connection = cursor = None
        try:
            if posting:
                verify_form('employee_self_service_csrf')
            connection = connect()
            if posting:
                connection.start_transaction(isolation_level='READ COMMITTED')
            cursor = connection.cursor(dictionary=True)
            profiles = employee_profiles(cursor, user_id)
            if not profiles:
                abort(403)
            if not posting and company_id is None:
                company_id = next(iter(profiles))
            if company_id not in profiles:
                abort(404)

            if posting:
                if not lock_company(cursor, company_id):
                    abort(404)
                profile = employee_profiles(cursor, user_id).get(company_id)
                if not profile:
                    abort(403)
                action = request.form.get('action')
                if action == 'update_phone':
                    phone = request.form.get('phone_number', '').strip()
                    if phone and (not re.fullmatch(r'[+0-9 ()-]{6,20}', phone)
                                  or sum(c.isdigit() for c in phone) < 6):
                        raise ValueError('Enter a contact number with 6 to 20 characters.')
                    cursor.execute('UPDATE users SET phone_number = %s WHERE user_id = %s', (phone or None, user_id))
                    audit(cursor, user_id, company_id, 'employee_contact_updated')
                    message = 'Contact number saved.'
                elif action == 'submit_leave':
                    leave_id = submit_leave(cursor, profile, user_id, request.form)
                    audit(cursor, user_id, company_id, 'employee_leave_submitted', leave_id)
                    message = 'Leave request submitted.'
                elif action == 'cancel_leave':
                    leave_id = request.form.get('leave_id', type=int)
                    cursor.execute(
                        """
                        UPDATE employee_leave_requests SET request_status = 'cancelled', decided_at = UTC_TIMESTAMP()
                        WHERE company_id = %s AND employee_id = %s AND requested_by_user_id = %s
                          AND leave_id = %s AND request_status = 'pending'
                        """,
                        (company_id, profile['employee_id'], user_id, leave_id)
                    )
                    if cursor.rowcount != 1:
                        raise ValueError('Only your own pending requests can be cancelled.')
                    audit(cursor, user_id, company_id, 'employee_leave_cancelled', leave_id)
                    message = 'Leave request cancelled.'
                else:
                    abort(400)
                connection.commit()
                flash(message, 'success')
            else:
                profile = profiles[company_id]
                cursor.execute(
                    """
                    SELECT leave_id, leave_type, start_date, end_date, request_status
                    FROM employee_leave_requests
                    WHERE company_id = %s AND employee_id = %s AND requested_by_user_id = %s
                    ORDER BY leave_id DESC
                    """,
                    (company_id, profile['employee_id'], user_id)
                )
                return render_template(
                    'employee_self_service.html', profile=profile, profiles=profiles.values(),
                    types=TYPES, requests=cursor.fetchall(),
                    annual_balance=annual_leave_balance(cursor, company_id, profile['employee_id']),
                    csrf_token=session.setdefault('employee_self_service_csrf', token_urlsafe(32)),
                ), 200, PRIVATE
        except ValueError as error:
            flash(str(error), 'error')
        except Error as error:
            app.logger.warning('Employee self-service database error %s', error.errno)
            return 'Unable to access employee self-service.', 503, PRIVATE
        finally:
            if cursor:
                cursor.close()
            if connection and connection.is_connected():
                if connection.in_transaction:
                    connection.rollback()
                connection.close()
        return redirect(url_for('employee_self_service', company_id=company_id))

    @app.route('/company/leave-requests', methods=['GET', 'POST'])
    def company_leave_requests():
        user_id = session.get('user_id')
        if not user_id:
            return redirect(url_for('login'))

        posting = request.method == 'POST'
        connection = cursor = None
        try:
            if posting:
                verify_form('company_leave_csrf')
            connection = connect()
            if posting:
                connection.start_transaction(isolation_level='READ COMMITTED')
            cursor = connection.cursor(dictionary=True)
            company = active_company(cursor, user_id)
            if not company or not can_review(cursor, company['company_id'], user_id):
                abort(403)
            company_id = company['company_id']
            if posting:
                if (request.form.get('company_id', type=int) != company_id or not lock_company(cursor, company_id)
                        or not can_review(cursor, company_id, user_id)):
                    abort(403)
                leave_id = request.form.get('leave_id', type=int)
                decision = request.form.get('decision')
                if request.form.get('action') == 'grant_leave':
                    grant_annual_leave(cursor, company_id, request.form)
                    audit(cursor, user_id, company_id, 'employee_annual_leave_credited')
                    message = 'Annual leave credit saved.'
                else:
                    review_leave(cursor, company_id, user_id, leave_id, decision,
                                 request.form.get('charged_days', '').strip())
                    audit(cursor, user_id, company_id, f'employee_leave_{decision}', leave_id)
                    message = 'Leave decision saved.'
                connection.commit()
                flash(message, 'success')
            else:
                cursor.execute(
                    """
                    SELECT l.leave_id, l.leave_type, l.start_date, l.end_date, l.request_status,
                           l.requested_by_user_id, l.charged_days, e.employee_number, e.employee_name
                    FROM employee_leave_requests AS l
                    JOIN payroll_employees AS e ON e.company_id = l.company_id AND e.employee_id = l.employee_id
                    WHERE l.company_id = %s
                    ORDER BY (l.request_status = 'pending') DESC, l.leave_id DESC
                    """,
                    (company_id,)
                )
                return render_template(
                    'company_leave_requests.html', company=company, requests=cursor.fetchall(), types=TYPES,
                    csrf_token=session.setdefault('company_leave_csrf', token_urlsafe(32)),
                ), 200, PRIVATE
        except ValueError as error:
            flash(str(error), 'error')
        except Error as error:
            app.logger.warning('Leave review database error %s', error.errno)
            return 'Unable to access leave requests.', 503, PRIVATE
        finally:
            if cursor:
                cursor.close()
            if connection and connection.is_connected():
                if connection.in_transaction:
                    connection.rollback()
                connection.close()
        return redirect(url_for('company_leave_requests'))
