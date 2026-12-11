from flask import abort, redirect, render_template, request, session, url_for
from mysql.connector import Error


def link_employee(cursor, company_id, form):
    number = form.get('employee_number', '').strip()
    email = form.get('employee_email', '').strip()
    if not number or len(number) > 30 or not email or len(email) > 150:
        raise ValueError('Enter an employee number and their account email.')
    cursor.execute(
        'SELECT employee_id FROM payroll_employees WHERE company_id = %s AND employee_number = %s',
        (company_id, number)
    )
    employee = cursor.fetchone()
    if not employee:
        raise ValueError('Choose an employee number from this company.')
    cursor.execute(
        """
        SELECT u.user_id
        FROM users AS u
        JOIN company_users AS cu ON cu.user_id = u.user_id
        JOIN user_company_roles AS ucr ON ucr.company_id = cu.company_id AND ucr.user_id = cu.user_id
        JOIN roles AS r ON r.role_id = ucr.role_id
        WHERE u.email = %s AND cu.company_id = %s AND cu.membership_status = 'active'
          AND u.account_status = 'active' AND r.role_name = 'Employee'
        """,
        (email, company_id)
    )
    account = cursor.fetchone()
    if not account:
        raise ValueError('Use an active login with the Employee role in this company.')

    cursor.execute(
        """
        SELECT employee_id, user_id FROM payroll_employee_accounts
        WHERE company_id = %s AND (employee_id = %s OR user_id = %s)
        """,
        (company_id, employee['employee_id'], account['user_id'])
    )
    links = cursor.fetchall()
    if links:
        if len(links) == 1 and links[0] == {
            'employee_id': employee['employee_id'], 'user_id': account['user_id']
        }:
            raise ValueError('These records are already linked.')
        raise ValueError('The employee number or login is already linked.')
    cursor.execute(
        'INSERT INTO payroll_employee_accounts (company_id, employee_id, user_id) VALUES (%s, %s, %s)',
        (company_id, employee['employee_id'], account['user_id'])
    )


def unlink_employee(cursor, company_id, form):
    number = form.get('employee_number', '').strip()
    cursor.execute(
        """
        SELECT e.employee_id FROM payroll_employee_accounts AS a
        JOIN payroll_employees AS e ON e.company_id = a.company_id AND e.employee_id = a.employee_id
        WHERE a.company_id = %s AND e.employee_number = %s
        """,
        (company_id, number)
    )
    link = cursor.fetchone()
    if not link:
        raise ValueError('There is no linked login for this employee number.')
    cursor.execute(
        'DELETE FROM payroll_employee_accounts WHERE company_id = %s AND employee_id = %s',
        (company_id, link['employee_id'])
    )


def finalise_run(cursor, company_id, run, user_id):
    if run['run_status'] != 'reviewed':
        raise ValueError('Only a reviewed draft can be finalised.')
    run_id = run['run_id']
    cursor.execute(
        """
        INSERT INTO payroll_payslips (company_id, run_id, employee_id, published_user_id)
        SELECT l.company_id, l.run_id, l.employee_id, a.user_id
        FROM payroll_run_lines AS l
        LEFT JOIN payroll_employee_accounts AS a ON a.company_id = l.company_id AND a.employee_id = l.employee_id
        WHERE l.company_id = %s AND l.run_id = %s
        """,
        (company_id, run_id)
    )
    if not cursor.rowcount:
        raise ValueError('The reviewed draft has no pay lines.')
    cursor.execute(
        """
        UPDATE payroll_runs SET run_status = 'finalised', finalised_by_user_id = %s,
            finalised_at = CURRENT_TIMESTAMP
        WHERE company_id = %s AND run_id = %s AND run_status = 'reviewed'
        """,
        (user_id, company_id, run_id)
    )
    if cursor.rowcount != 1:
        raise ValueError('The pay run changed before finalisation. Refresh and try again.')


def own_payslips(cursor, user_id, payslip_id):
    cursor.execute(
        """
        SELECT p.payslip_id, r.period_start, r.period_end,
               COALESCE(NULLIF(c.trading_name, ''), c.registered_name) AS company_name,
               l.employee_number, l.employee_name, l.base_pay, l.extra_pay, l.manual_deductions, l.unpaid_leave_amount,
               l.base_pay + l.extra_pay - l.unpaid_leave_amount AS gross_pay,
               l.base_pay + l.extra_pay - l.unpaid_leave_amount - l.manual_deductions AS net_pay
        FROM payroll_payslips AS p
        JOIN payroll_runs AS r ON r.company_id = p.company_id AND r.run_id = p.run_id
        JOIN payroll_run_lines AS l ON l.company_id = p.company_id AND l.run_id = p.run_id
                                   AND l.employee_id = p.employee_id
        JOIN payroll_employee_accounts AS a ON a.company_id = p.company_id AND a.employee_id = p.employee_id
                                           AND a.user_id = p.published_user_id
        JOIN companies AS c ON c.company_id = p.company_id
        JOIN company_users AS cu ON cu.company_id = p.company_id AND cu.user_id = a.user_id
        JOIN users AS u ON u.user_id = cu.user_id
        WHERE p.published_user_id = %s AND r.run_status = 'finalised'
          AND cu.membership_status = 'active' AND u.account_status = 'active'
          AND EXISTS (
              SELECT 1 FROM user_company_roles AS ucr JOIN roles AS role ON role.role_id = ucr.role_id
              WHERE ucr.company_id = cu.company_id AND ucr.user_id = cu.user_id AND role.role_name = 'Employee'
          )
          AND (%s IS NULL OR p.payslip_id = %s)
        ORDER BY r.period_end DESC, p.payslip_id DESC
        """,
        (user_id, payslip_id, payslip_id)
    )
    return cursor.fetchall()


def register_my_payslips(app, connect):
    @app.route('/payroll/my-payslips')
    def my_payslips():
        user_id = session.get('user_id')
        if not user_id:
            return redirect(url_for('login'))

        selected = request.args.get('payslip_id', type=int)
        if 'payslip_id' in request.args and selected is None:
            abort(404)

        connection = cursor = None
        try:
            connection = connect()
            cursor = connection.cursor(dictionary=True)
            slips = own_payslips(cursor, user_id, selected)
            if selected is not None and not slips:
                abort(404)
            return render_template('my_payslips.html', slips=slips, selected=selected), 200, {
                'Cache-Control': 'no-store',
            }
        except Error:
            app.logger.exception('Unable to load employee payslips')
            return 'Unable to load your payslips.', 503
        finally:
            if cursor:
                cursor.close()
            if connection and connection.is_connected():
                connection.close()
