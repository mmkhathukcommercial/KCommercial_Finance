from decimal import Decimal


def payroll_payment_position(cursor, company_id, run_id):
    cursor.execute(
        """
        SELECT a.account_id AS wages_account_id, jl.credit AS net_payable
        FROM payroll_ledger_postings AS posted
        JOIN journal_entries AS j ON j.company_id = posted.company_id
                                 AND j.journal_entry_id = posted.journal_entry_id
        JOIN journal_lines AS jl ON jl.journal_entry_id = j.journal_entry_id
        JOIN accounts AS a ON a.company_id = j.company_id AND a.account_id = jl.account_id
        WHERE posted.company_id = %s AND posted.run_id = %s AND j.entry_status = 'posted'
          AND a.account_code = '2550' AND a.account_type = 'Liability'
          AND jl.debit = 0 AND jl.credit > 0
        """,
        (company_id, run_id)
    )
    payable = cursor.fetchone()
    cursor.execute(
        """
        SELECT p.payment_date, p.payment_reference, p.amount, p.journal_entry_id, b.bank_name,
               RIGHT(b.account_number, 4) AS account_suffix
        FROM payroll_payments AS p
        JOIN company_bank_accounts AS b ON b.bank_account_id = p.bank_account_id AND b.company_id = p.company_id
        WHERE p.company_id = %s AND p.run_id = %s
        ORDER BY p.payment_date, p.payment_id
        """,
        (company_id, run_id)
    )
    payments = cursor.fetchall()
    outstanding = payable['net_payable'] - sum((p['amount'] for p in payments), Decimal('0.00')) if payable else None
    return payable, outstanding, payments


def linked_payroll_banks(cursor, company_id):
    cursor.execute(
        """
        SELECT b.bank_account_id, b.bank_name, RIGHT(b.account_number, 4) AS account_suffix,
               a.account_id
        FROM company_bank_accounts AS b
        JOIN accounts AS a ON a.company_id = b.company_id AND a.account_id = b.ledger_account_id
        WHERE b.company_id = %s AND b.account_status = 'active'
          AND a.account_status = 'active' AND a.account_type = 'Asset'
        ORDER BY b.bank_name, b.bank_account_id
        """,
        (company_id,)
    )
    return cursor.fetchall()


def record_payroll_payment(cursor, company_id, run, user_id, payment_date, amount, bank_id,
                           reference, period_locked):
    if run['run_status'] != 'finalised':
        raise ValueError('Only a finalised run can have payroll payments.')
    if payment_date < run['period_end']:
        raise ValueError('The payment date must be on or after the pay run end date.')
    if not bank_id or not reference or len(reference) > 100 or amount <= 0:
        raise ValueError('Enter a positive amount, bank account and bank reference of up to 100 characters.')

    cursor.execute(
        """
        SELECT payment_id FROM payroll_payments
        WHERE company_id = %s AND bank_account_id = %s AND payment_reference = %s
        """,
        (company_id, bank_id, reference)
    )
    if cursor.fetchone():
        raise ValueError('That bank reference is already recorded for this bank account.')
    payable, outstanding, _ = payroll_payment_position(cursor, company_id, run['run_id'])
    if not payable:
        raise ValueError('Post the payroll run to the General Ledger before recording a payment.')
    if amount > outstanding:
        raise ValueError('The payment amount exceeds the net wages outstanding for this run.')
    if period_locked(cursor, company_id, payment_date):
        raise ValueError('The accounting period for this payment is locked.')

    bank = next((row for row in linked_payroll_banks(cursor, company_id) if row['bank_account_id'] == bank_id), None)
    if not bank:
        raise ValueError('Choose an active bank account linked to this company’s ledger.')

    cursor.execute(
        """
        SELECT account_id FROM accounts
        WHERE company_id = %s AND account_id = %s AND account_status = 'active'
        """,
        (company_id, payable['wages_account_id'])
    )
    if not cursor.fetchone():
        raise ValueError('The Net Wages Payable account on the payroll journal must be active.')

    prefix = f'JRN-{payment_date.year}-'
    cursor.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
               + 1 AS next_number
        FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
        """,
        (company_id, f'{prefix}%')
    )
    number = f"{prefix}{int(cursor.fetchone()['next_number']):06d}"
    description = f'Payroll payment for run #{run["run_id"]}'
    cursor.execute(
        """
        INSERT INTO journal_entries (company_id, entry_number, reference_number, entry_date,
                                     description, entry_status, created_by_user_id)
        VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, number, reference, payment_date, description, user_id)
    )
    journal_id = cursor.lastrowid
    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        [(journal_id, payable['wages_account_id'], description, amount, 0),
         (journal_id, bank['account_id'], description, 0, amount)]
    )
    cursor.execute(
        """
        INSERT INTO payroll_payments (company_id, run_id, bank_account_id, payment_date,
                                      payment_reference, amount, journal_entry_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (company_id, run['run_id'], bank_id, payment_date, reference, amount, journal_id)
    )
    return number
