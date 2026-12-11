from decimal import Decimal


MAX_JOURNAL_AMOUNT = Decimal('9999999999999.99')


def post_payroll_run(cursor, company_id, run, user_id, period_locked):
    if run['run_status'] != 'finalised':
        raise ValueError('Only a finalised payroll run can be posted to the ledger.')

    run_id = run['run_id']
    cursor.execute(
        'SELECT journal_entry_id FROM payroll_ledger_postings WHERE company_id = %s AND run_id = %s',
        (company_id, run_id)
    )
    posting = cursor.fetchone()
    if posting:
        return posting['journal_entry_id'], False

    entry_date = run['period_end']
    if period_locked(cursor, company_id, entry_date):
        raise ValueError('The accounting period for this pay run is locked.')

    cursor.execute(
        """
        SELECT SUM(base_pay + extra_pay - unpaid_leave_amount) AS gross, SUM(manual_deductions) AS deductions
        FROM payroll_run_lines WHERE company_id = %s AND run_id = %s
        """,
        (company_id, run_id)
    )
    totals = cursor.fetchone()
    gross, deductions = totals['gross'], totals['deductions']
    if gross is None or not 0 < gross <= MAX_JOURNAL_AMOUNT or not 0 <= deductions <= gross:
        raise ValueError('The pay run has no valid totals for ledger posting.')
    net = gross - deductions

    cursor.execute(
        """
        SELECT account_id, account_code, account_name, account_type FROM accounts
        WHERE company_id = %s AND account_status = 'active' AND account_code IN ('5100', '2550', '2560')
        FOR UPDATE
        """,
        (company_id,)
    )
    accounts = {row['account_code']: row for row in cursor.fetchall()}
    amounts = [
        ('5100', 'Salaries and Wages', 'Expense', gross, 0),
        ('2550', 'Net Wages Payable', 'Liability', 0, net),
        ('2560', 'Manual Payroll Deductions Payable', 'Liability', 0, deductions),
    ]
    lines = []
    for code, name, account_type, debit, credit in amounts:
        if not debit and not credit:
            continue
        account = accounts.get(code, {})
        if account.get('account_name') != name or account.get('account_type') != account_type:
            raise ValueError(f'Posting needs active account {code} {name} ({account_type}).')
        lines.append((account['account_id'], name, debit, credit))

    reference = f'PAYROLL-{run_id}'
    cursor.execute(
        """
        INSERT INTO journal_entries (
            company_id, entry_number, reference_number, entry_date, description,
            entry_status, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, reference, reference, entry_date,
         f'Test payroll for {run["period_start"]} to {entry_date}', user_id)
    )
    journal_id = cursor.lastrowid
    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        [(journal_id, *line) for line in lines]
    )
    cursor.execute(
        'INSERT INTO payroll_ledger_postings (company_id, run_id, journal_entry_id) VALUES (%s, %s, %s)',
        (company_id, run_id, journal_id)
    )
    return journal_id, True
