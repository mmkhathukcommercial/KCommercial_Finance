import re
from decimal import Decimal


def annual_leave_balance(cursor, company_id, employee_id):
    cursor.execute(
        """
        SELECT
            COALESCE((SELECT SUM(days) FROM employee_annual_leave_credits
                      WHERE company_id = %s AND employee_id = %s), 0)
            - COALESCE((SELECT SUM(charged_days) FROM employee_leave_requests
                        WHERE company_id = %s AND employee_id = %s AND leave_type = 'annual'
                          AND request_status = 'approved'), 0) AS available
        """,
        (company_id, employee_id, company_id, employee_id)
    )
    return cursor.fetchone()['available']


def days_value(value):
    if not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,2})?', value):
        raise ValueError('Enter a positive day count with up to two decimals.')
    days = Decimal(value)
    if days <= 0:
        raise ValueError('Enter a positive day count.')
    return days


def grant_annual_leave(cursor, company_id, form):
    number = form.get('employee_number', '').strip()
    reference = form.get('credit_reference', '').strip()
    if not number or len(number) > 30 or not reference or len(reference) > 60:
        raise ValueError('Enter an employee number and a reference of up to 60 characters.')
    days = days_value(form.get('credit_days', '').strip())
    cursor.execute(
        'SELECT employee_id FROM payroll_employees WHERE company_id = %s AND employee_number = %s',
        (company_id, number)
    )
    employee = cursor.fetchone()
    if not employee:
        raise ValueError('Select an employee from this company.')
    cursor.execute(
        """
        SELECT 1 FROM employee_annual_leave_credits
        WHERE company_id = %s AND employee_id = %s AND credit_reference = %s
        """,
        (company_id, employee['employee_id'], reference)
    )
    if cursor.fetchone():
        raise ValueError('This leave credit reference has already been used for the employee.')
    cursor.execute(
        """
        INSERT INTO employee_annual_leave_credits (company_id, employee_id, days, credit_reference)
        VALUES (%s, %s, %s, %s)
        """,
        (company_id, employee['employee_id'], days, reference)
    )


def approved_unpaid_leave(cursor, company_id, run, employee_id=None):
    employee_filter = ' AND l.employee_id = %s' if employee_id is not None else ''
    params = (company_id, run['period_end'], run['period_start'])
    if employee_id is not None:
        params += (employee_id,)
    cursor.execute(
        """
        SELECT e.employee_number, l.start_date, l.end_date
        FROM employee_leave_requests AS l
        JOIN payroll_employees AS e ON e.company_id = l.company_id AND e.employee_id = l.employee_id
        WHERE l.company_id = %s AND l.leave_type = 'unpaid' AND l.request_status = 'approved'
          AND l.start_date <= %s AND l.end_date >= %s
        """ + employee_filter + ' ORDER BY l.start_date, e.employee_number',
        params
    )
    return cursor.fetchall()
