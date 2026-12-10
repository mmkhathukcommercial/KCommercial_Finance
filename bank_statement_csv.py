import csv
import io
import re
from collections import Counter
from datetime import date
from decimal import Decimal

MAX_CSV_BYTES = 1024 * 1024
HEADERS = ['date', 'description', 'reference', 'deposit', 'withdrawal']


def parse_bank_statement_csv(data, start_date, end_date):
    if len(data) > MAX_CSV_BYTES:
        raise ValueError('Choose a CSV file no larger than 1 MB.')

    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError as error:
        raise ValueError('Save the bank statement as UTF-8 CSV.') from error

    reader = csv.reader(io.StringIO(text, newline=''), strict=True)
    rows = []
    try:
        header = next(reader, [])
        if [column.strip().lower() for column in header] != HEADERS:
            raise ValueError('Use the CSV headers: ' + ', '.join(HEADERS) + '.')

        for fields in reader:
            if not fields or all(not field.strip() for field in fields):
                continue

            row_number = reader.line_num
            if len(fields) != len(HEADERS):
                raise ValueError(f'CSV line {row_number}: expected five columns.')

            date_text, description, reference, deposit_text, withdrawal_text = (
                field.strip() for field in fields
            )
            try:
                transaction_date = date.fromisoformat(date_text)
                if date_text != transaction_date.isoformat():
                    raise ValueError
            except ValueError as error:
                raise ValueError(f'CSV line {row_number}: use a YYYY-MM-DD date.') from error

            if not start_date <= transaction_date <= end_date:
                raise ValueError(f'CSV line {row_number}: date is outside the statement period.')

            if not description or len(description) > 255 or len(reference) > 100:
                raise ValueError(
                    f'CSV line {row_number}: enter a description of up to 255 '
                    'characters and a reference of up to 100 characters.'
                )

            amounts = (deposit_text or '0', withdrawal_text or '0')
            if any(not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', value) for value in amounts):
                raise ValueError(
                    f'CSV line {row_number}: enter amounts like 2500.00 '
                    'without currency symbols, commas or minus signs.'
                )
            deposit, withdrawal = map(Decimal, amounts)
            if (deposit > 0) == (withdrawal > 0):
                raise ValueError(
                    f'CSV line {row_number}: enter a positive deposit or withdrawal, not both.'
                )

            rows.append((transaction_date, description, reference or None, deposit, withdrawal))
    except csv.Error as error:
        raise ValueError(f'CSV formatting error near line {reader.line_num}.') from error

    if not rows:
        raise ValueError('The CSV contains no transactions.')
    return rows


def new_statement_rows(imported_rows, existing_rows):
    remaining = Counter(existing_rows)
    new_rows = []
    for row in imported_rows:
        if remaining[row]:
            remaining[row] -= 1
        else:
            new_rows.append(row)
    return new_rows
