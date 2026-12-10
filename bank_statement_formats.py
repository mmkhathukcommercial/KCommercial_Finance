import csv
import io
import re
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import unescape

from bank_statement_csv import HEADERS, MAX_CSV_BYTES, parse_bank_statement_csv


def parse_statement_file(data, extension, start_date, end_date):
    if len(data) > MAX_CSV_BYTES:
        raise ValueError('Choose a statement file no larger than 1 MB.')

    if extension == 'csv':
        return parse_bank_statement_csv(data, start_date, end_date)

    fields = parse_ofx(data) if extension == 'ofx' else parse_pdf(data)
    # Validate and normalise every format with the established statement rules.
    buffer = io.StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(HEADERS)
    writer.writerows(fields)
    try:
        return parse_bank_statement_csv(buffer.getvalue().encode('utf-8'), start_date, end_date)
    except ValueError as error:
        raise ValueError(f'{extension.upper()} transaction validation failed: {error}') from error


def parse_ofx(data):
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            text = data.decode('cp1252')
        except UnicodeDecodeError as error:
            raise ValueError('The OFX file uses an unsupported character encoding.') from error

    statements = re.findall(r'<STMTRS\s*>(.*?)</STMTRS\s*>', text, re.I | re.S)
    if len(statements) != 1 or len(re.findall(r'<STMTRS\s*>', text, re.I)) != 1:
        raise ValueError('Choose an OFX file containing one bank account statement.')

    def field(block, tag):
        values = re.findall(rf'<{tag}\s*>([^<\r\n]*)', block, re.I)
        if len(values) > 1:
            raise ValueError(f'The OFX statement repeats {tag} in one record.')
        return unescape(values[0].strip()) if values else ''

    statement = statements[0]
    if field(statement, 'CURDEF').upper() != 'ZAR':
        raise ValueError('This importer supports OFX statements in ZAR.')

    lists = re.findall(r'<BANKTRANLIST\s*>(.*?)</BANKTRANLIST\s*>', statement, re.I | re.S)
    if len(lists) != 1:
        raise ValueError('The OFX file must contain one bank transaction list.')

    transactions = re.findall(r'<STMTTRN\s*>(.*?)</STMTTRN\s*>', lists[0], re.I | re.S)
    if not transactions or len(transactions) != len(re.findall(r'<STMTTRN\s*>', lists[0], re.I)):
        raise ValueError('The OFX transaction list is empty or incomplete.')

    rows = []
    seen_ids = set()
    for number, block in enumerate(transactions, 1):
        posted = field(block, 'DTPOSTED')
        amount = field(block, 'TRNAMT')
        transaction_id = field(block, 'FITID')
        if not re.fullmatch(r'[0-9]{8}(?:[0-9]{6}(?:\.[0-9]+)?)?(?:\[[^\[\]]+\])?', posted):
            raise ValueError(f'OFX transaction {number}: invalid posting date.')
        try:
            posted_date = date.fromisoformat(f'{posted[:4]}-{posted[4:6]}-{posted[6:8]}')
        except ValueError as error:
            raise ValueError(f'OFX transaction {number}: invalid posting date.') from error
        if not re.fullmatch(r'[+-]?[0-9]{1,13}(?:\.[0-9]{1,2})?', amount):
            raise ValueError(f'OFX transaction {number}: invalid amount.')
        if not transaction_id or transaction_id in seen_ids:
            raise ValueError(f'OFX transaction {number}: missing or repeated FITID.')
        seen_ids.add(transaction_id)
        if any(field(block, tag) for tag in ('CORRECTFITID', 'CORRECTACTION')):
            raise ValueError(f'OFX transaction {number}: correction records require manual review.')

        value = Decimal(amount)
        description = field(block, 'NAME') or field(block, 'MEMO') or field(block, 'TRNTYPE')
        rows.append((posted_date.isoformat(), description, transaction_id, max(value, 0), max(-value, 0)))
    return rows


def parse_pdf(data):
    from pypdf import PdfReader

    if not data.startswith(b'%PDF-'):
        raise ValueError('Choose a PDF statement file.')

    try:
        document = PdfReader(io.BytesIO(data))
        if document.is_encrypted or not 1 <= len(document.pages) <= 20:
            raise ValueError('The PDF must be unencrypted and have between 1 and 20 pages.')
        pages = [page.extract_text(extraction_mode='layout') or '' for page in document.pages]
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('The PDF could not be read. Use a text-based statement or export CSV.') from error

    rows = []
    for number, page in enumerate(pages, 1):
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        headers = [index for index, line in enumerate(lines)
                   if line.lower().split() == HEADERS]
        ends = [index for index, line in enumerate(lines)
                if line.lower() == 'end of transactions']
        if len(headers) != 1 or len(ends) != 1 or headers[0] >= ends[0]:
            raise ValueError(
                f'PDF page {number}: unsupported statement layout. '
                'Use the sample layout or export the statement as CSV or OFX.'
            )
        for line in lines[headers[0] + 1:ends[0]]:
            fields = re.split(r'\s{2,}', line)
            if len(fields) != 5:
                raise ValueError(f'PDF page {number}: could not read all five transaction columns.')
            rows.append([field if field != '-' else '' for field in fields])

    return rows
