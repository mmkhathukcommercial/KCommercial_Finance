from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal('0.01')
VAT_ACCOUNTS = {
    'input': ('1300', '1310', 'Asset', 'Deferred VAT Input'),
    'output': ('2100', '2110', 'Liability', 'Deferred VAT Output'),
}


def read_vat_basis(cursor, company_id, entry_date):
    cursor.execute(
        """
        SELECT vat_registered, vat_method, effective_date
        FROM company_vat_settings WHERE company_id = %s FOR UPDATE
        """,
        (company_id,)
    )
    settings = cursor.fetchone()
    if (not settings or settings['vat_registered'] != 'Yes'
            or settings['vat_method'] not in {'invoice_basis', 'payments_basis'}
            or (settings['effective_date'] and entry_date < settings['effective_date'])):
        raise ValueError('VAT posting requires active VAT settings for this date.')
    return settings['vat_method']


def document_vat_account(cursor, company_id, entry_date, side):
    basis = read_vat_basis(cursor, company_id, entry_date)
    control, deferred, account_type, deferred_name = VAT_ACCOUNTS[side]
    code = deferred if basis == 'payments_basis' else control
    cursor.execute(
        """
        SELECT account_id, account_name FROM accounts
        WHERE company_id = %s AND account_code = %s
          AND account_type = %s AND account_status = 'active'
        FOR UPDATE
        """,
        (company_id, code, account_type)
    )
    account = cursor.fetchone()
    if not account or (basis == 'payments_basis' and account['account_name'] != deferred_name):
        raise ValueError(f'VAT posting requires the active VAT account {code}.')
    return account['account_id']


def payment_vat_amount(document_gross, document_vat, previously_paid, previously_recognised, payment):
    paid = previously_paid + payment
    if not 0 < payment or paid > document_gross:
        raise ValueError('Payment VAT cannot exceed the linked document balance.')
    target = (document_vat * paid / document_gross).quantize(CENT, rounding=ROUND_HALF_UP)
    difference = target - previously_recognised
    if difference < 0:
        raise ValueError('Previously recognised VAT exceeds the expected cumulative amount.')
    return difference


def prepare_cash_vat(cursor, company_id, document_id, entry_date, side,
                     document_gross, document_vat, payment):
    if not document_vat:
        return None
    control, deferred, account_type, deferred_name = VAT_ACCOUNTS[side]
    cursor.execute(
        """
        SELECT a.account_id, a.account_code, a.account_name, a.account_status
        FROM journal_lines AS jl
        INNER JOIN accounts AS a ON a.company_id = %s AND a.account_id = jl.account_id
        WHERE jl.journal_entry_id = %s AND a.account_type = %s
          AND a.account_code IN (%s, %s)
        FOR UPDATE
        """,
        (company_id, document_id, account_type, control, deferred)
    )
    source = cursor.fetchall()
    if len(source) != 1:
        raise ValueError('The original document needs exactly one VAT posting.')
    source = source[0]
    if source['account_code'] == control:
        return None
    if source['account_name'] != deferred_name or source['account_status'] != 'active':
        raise ValueError('The original deferred VAT account must be active.')
    if read_vat_basis(cursor, company_id, entry_date) != 'payments_basis':
        raise ValueError('This deferred VAT document requires payments-basis settings on the payment date.')
    cursor.execute(
        """
        SELECT draft_id FROM vat_review_finalisations
        WHERE company_id = %s AND %s BETWEEN period_start AND period_end
        LIMIT 1
        """,
        (company_id, entry_date)
    )
    if cursor.fetchone():
        raise ValueError('The payment date falls in a finalised VAT review period.')
    cursor.execute(
        """
        SELECT account_id FROM accounts WHERE company_id = %s AND account_code = %s
          AND account_type = %s AND account_status = 'active'
        FOR UPDATE
        """,
        (company_id, control, account_type)
    )
    target = cursor.fetchone()
    if not target:
        raise ValueError(f'An active VAT control account {control} is required.')
    cursor.execute(
        """
        SELECT COALESCE(SUM(r.gross_amount), 0) AS gross_paid,
               COALESCE(SUM(r.vat_amount), 0) AS recognised,
               MAX(je.entry_date) AS latest_payment_date
        FROM vat_cash_recognitions AS r
        INNER JOIN journal_entries AS je
            ON je.company_id = r.company_id AND je.journal_entry_id = r.payment_journal_id
        WHERE r.company_id = %s AND r.document_journal_id = %s
        """,
        (company_id, document_id)
    )
    totals = cursor.fetchone()
    if totals['latest_payment_date'] and entry_date < totals['latest_payment_date']:
        raise ValueError('Allocate taxable payments for this document in payment-date order.')
    amount = payment_vat_amount(document_gross, document_vat, totals['gross_paid'], totals['recognised'], payment)
    debit, credit = (target['account_id'], source['account_id']) if side == 'input' else (source['account_id'], target['account_id'])
    return debit, credit, amount


def remember_cash_vat(cursor, company_id, document_journal_id, payment_journal_id, vat_journal_id, gross, vat):
    cursor.execute(
        """
        INSERT INTO vat_cash_recognitions (
            company_id, document_journal_id, payment_journal_id, vat_journal_id, gross_amount, vat_amount
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (company_id, document_journal_id, payment_journal_id, vat_journal_id, gross, vat)
    )
