
from flask import Flask, render_template, request, redirect, url_for, session, flash
from mysql.connector import Error
from db import get_db_connection
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import datetime, date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import os
import re
import calendar
from inventory import register_inventory
from payments_basis_vat import (
    document_vat_account, prepare_cash_vat, read_vat_basis, remember_cash_vat,
)

# Load database environment variables
load_dotenv()

app = Flask(__name__)

app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(minutes=15)
app.config['SESSION_REFRESH_EACH_REQUEST'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

app.secret_key = os.getenv("SECRET_KEY")

if not app.secret_key:
    raise RuntimeError("SECRET_KEY is missing from your .env file")


# ============================================================
# PASSWORD VALIDATION
# ============================================================

def valid_password(password):
    return (
        len(password) >= 8
        and bool(re.search(r'[A-Za-z]', password))
        and bool(re.search(r'[0-9]', password))
        and bool(re.search(r'[^A-Za-z0-9]', password))
    )


# ============================================================
# ROLE MANAGEMENT
# ============================================================

def get_role_id(cursor, role_name):

    cursor.execute(
        """
        SELECT role_id
        FROM roles
        WHERE role_name = %s
        """,
        (role_name,)
    )

    role = cursor.fetchone()

    if not role:
        raise Exception(f'{role_name} role was not found.')

    return role[0]


# ============================================================
# USER VALIDATION
# ============================================================

def check_existing_user(cursor, email, identity_number):
    cursor.execute(
        """
        SELECT email, identity_number
        FROM users
        WHERE email = %s OR identity_number = %s
        """,
        (email, identity_number)
    )

    existing_user = cursor.fetchone()

    if existing_user:
        if existing_user[0] == email:
            return 'This email address is already registered.'

        if existing_user[1] == identity_number:
            return 'This identification number is already registered.'

    return None


# <Director and Owner Form Validation>

def get_company_people_from_form():

    directors = []
    owners = []

    director_names = request.form.getlist('director_name[]')
    director_ids = request.form.getlist('director_id[]')
    director_positions = request.form.getlist('director_position[]')
    director_emails = request.form.getlist('director_email[]')
    director_phones = request.form.getlist('director_phone[]')

    owner_names = request.form.getlist('owner_name[]')
    owner_ids = request.form.getlist('owner_id[]')
    ownership_percentages = request.form.getlist('ownership_percentage[]')
    owner_emails = request.form.getlist('owner_email[]')
    owner_phones = request.form.getlist('owner_phone[]')

    director_count = max(
        len(director_names),
        len(director_ids),
        len(director_positions),
        len(director_emails),
        len(director_phones)
    )

    for index in range(director_count):

        name = director_names[index].strip() if index < len(director_names) else ''
        identity_number = director_ids[index].strip() if index < len(director_ids) else ''
        position = director_positions[index].strip() if index < len(director_positions) else ''
        email = director_emails[index].strip().lower() if index < len(director_emails) else ''
        phone = director_phones[index].strip() if index < len(director_phones) else ''

        if not any([name, identity_number, position, email, phone]):
            continue

        if not name:
            return None, None, 'Enter the name for every director added.'

        if email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            return None, None, 'Enter a valid email address for each director.'

        if phone and not re.fullmatch(r'\d{10}', phone):
            return None, None, 'Enter a valid 10-digit phone number for each director.'

        directors.append((
            name,
            identity_number or None,
            position or None,
            email or None,
            phone or None
        ))

    owner_count = max(
        len(owner_names),
        len(owner_ids),
        len(ownership_percentages),
        len(owner_emails),
        len(owner_phones)
    )

    total_ownership = Decimal('0.00')

    for index in range(owner_count):

        name = owner_names[index].strip() if index < len(owner_names) else ''
        identity_number = owner_ids[index].strip() if index < len(owner_ids) else ''
        percentage_text = ownership_percentages[index].strip() if index < len(ownership_percentages) else ''
        email = owner_emails[index].strip().lower() if index < len(owner_emails) else ''
        phone = owner_phones[index].strip() if index < len(owner_phones) else ''

        if not any([name, identity_number, percentage_text, email, phone]):
            continue

        if not name:
            return None, None, 'Enter the name for every owner or shareholder added.'

        if not percentage_text:
            return None, None, 'Enter the ownership percentage for every owner or shareholder.'

        try:
            percentage = Decimal(percentage_text)

            if not percentage.is_finite():
                raise InvalidOperation

            if percentage <= 0 or percentage > 100:
                return None, None, 'Each ownership percentage must be greater than 0 and no more than 100.'

            if percentage.as_tuple().exponent < -2:
                return None, None, 'Ownership percentages can have a maximum of two decimal places.'

        except (InvalidOperation, ValueError):
            return None, None, 'Enter a valid ownership percentage.'

        if email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            return None, None, 'Enter a valid email address for each owner or shareholder.'

        if phone and not re.fullmatch(r'\d{10}', phone):
            return None, None, 'Enter a valid 10-digit phone number for each owner or shareholder.'

        total_ownership += percentage

        owners.append((
            name,
            identity_number or None,
            percentage,
            email or None,
            phone or None
        ))

    if total_ownership > Decimal('100.00'):
        return None, None, 'The combined ownership percentage cannot exceed 100%.'

    return directors, owners, None


# <Save Directors and Owners>

def save_company_people(cursor, company_id, directors, owners):

    if directors:
        director_values = [
            (company_id, name, identity_number, position, email, phone)
            for name, identity_number, position, email, phone in directors
        ]

        cursor.executemany(
            """
            INSERT INTO company_directors (
                company_id, director_name, director_id_number,
                director_position, director_email, director_phone
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            director_values
        )

    if owners:
        owner_values = [
            (company_id, name, identity_number, percentage, email, phone)
            for name, identity_number, percentage, email, phone in owners
        ]

        cursor.executemany(
            """
            INSERT INTO company_owners (
                company_id, owner_name, owner_id_number,
                ownership_percentage, owner_email, owner_phone
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            owner_values
        )


# <Configuration Value Validation>

def parse_optional_decimal(
    value,
    field_name,
    minimum=Decimal('0'),
    maximum=None
):

    value = (value or '').strip()

    if value == '':
        return None, None

    try:
        number = Decimal(value)

        if not number.is_finite():
            raise InvalidOperation

        if number < minimum:
            return None, f'{field_name} cannot be less than {minimum}.'

        if maximum is not None and number > maximum:
            return None, f'{field_name} cannot be greater than {maximum}.'

        return number, None

    except (InvalidOperation, ValueError):
        return None, f'Enter a valid value for {field_name}.'


def parse_optional_integer(value, field_name, maximum=None):

    value = (value or '').strip()

    if value == '':
        return None, None

    try:
        number = int(value)

        if number < 0:
            raise ValueError

        if maximum is not None and number > maximum:
            raise ValueError

        return number, None

    except ValueError:
        return None, f'Enter a valid value for {field_name}.'


def parse_optional_date(value, field_name):

    value = (value or '').strip()

    if value == '':
        return None, None

    try:
        return datetime.strptime(value, '%Y-%m-%d').date(), None

    except ValueError:
        return None, f'Enter a valid date for {field_name}.'


# <Configuration Form Validation>

def get_company_configuration_from_form():

    configuration = {
        'payment_terms': [],
        'financing': [],
        'bank_accounts': [],
        'vat': {},
        'payroll': {}
    }

    # <Customer and Supplier Payment Terms>

    for party_type in ('customer', 'supplier'):

        credit_text = request.form.get(
            f'{party_type}_credit_days', ''
        ).strip()

        discount_percent_text = request.form.get(
            f'{party_type}_discount_percent', ''
        ).strip()

        discount_days_text = request.form.get(
            f'{party_type}_discount_days', ''
        ).strip()

        description = request.form.get(
            f'{party_type}_payment_description', ''
        ).strip() or None

        credit_days, error = parse_optional_integer(
            credit_text, f'{party_type} credit days'
        )

        if error:
            return None, error

        if credit_days is None:
            return None, f'Enter the {party_type} credit days.'

        discount_percent, error = parse_optional_decimal(
            discount_percent_text,
            f'{party_type} early payment discount',
            Decimal('0'),
            Decimal('100')
        )

        if error:
            return None, error

        discount_days, error = parse_optional_integer(
            discount_days_text,
            f'{party_type} early payment discount days'
        )

        if error:
            return None, error

        if discount_percent is not None and discount_days is None:
            return None, f'Enter the number of discount days for {party_type} terms.'

        if discount_days is not None and discount_percent is None:
            return None, f'Enter the discount percentage for {party_type} terms.'

        if discount_days is not None and discount_days > credit_days:
            return None, f'{party_type.capitalize()} discount days cannot exceed the credit days.'

        configuration['payment_terms'].append({
            'party_type': party_type,
            'term_name': (
                'Default Customer Terms'
                if party_type == 'customer'
                else 'Default Supplier Terms'
            ),
            'credit_days': credit_days,
            'discount_percent': discount_percent,
            'discount_days': discount_days,
            'description': description
        })

    # <VAT Settings>

    vat_registered = request.form.get(
        'vat_registered', ''
    ).strip()

    vat_number = request.form.get(
        'vat_number', ''
    ).strip() or None

    vat_method = request.form.get(
        'vat_method', ''
    ).strip() or None

    vat_period_frequency = request.form.get(
        'vat_period_frequency', ''
    ).strip() or None

    if vat_registered not in {'Yes', 'No'}:
        return None, 'Select a valid VAT registration option.'

    if vat_registered == 'Yes':

        if not vat_number:
            return None, 'Enter the VAT number for the VAT-registered business.'

        if vat_method not in {'invoice_basis', 'payments_basis'}:
            return None, 'Select a valid VAT accounting method.'

        if vat_period_frequency not in {
            'monthly', 'bi_monthly', 'six_monthly'
        }:
            return None, 'Select a valid VAT period frequency.'

    else:
        vat_number = None
        vat_method = None
        vat_period_frequency = None

    configuration['vat'] = {
        'vat_registered': vat_registered,
        'vat_number': vat_number,
        'vat_method': vat_method,
        'vat_period_frequency': vat_period_frequency
    }

    # <Payroll Settings>

    payroll_required = request.form.get(
        'payroll_required', ''
    ).strip()

    payroll_frequency = request.form.get(
        'payroll_frequency', ''
    ).strip() or None

    if payroll_required not in {'Yes', 'No'}:
        return None, 'Select a valid payroll option.'

    if payroll_required == 'Yes':

        if payroll_frequency not in {
            'weekly', 'fortnightly', 'monthly'
        }:
            return None, 'Select a valid payroll frequency.'

    else:
        payroll_frequency = None

    configuration['payroll'] = {
        'payroll_required': payroll_required,
        'payroll_frequency': payroll_frequency
    }

    # <Financing Arrangements>

    financing_fields = {
        'financing_type': request.form.getlist('financing_type[]'),
        'lender_name': request.form.getlist('lender_name[]'),
        'agreement_reference': request.form.getlist('agreement_reference[]'),
        'original_amount': request.form.getlist('original_amount[]'),
        'outstanding_amount': request.form.getlist('outstanding_amount[]'),
        'interest_rate': request.form.getlist('interest_rate[]'),
        'monthly_installment': request.form.getlist('monthly_installment[]'),
        'start_date': request.form.getlist('financing_start_date[]'),
        'end_date': request.form.getlist('financing_end_date[]'),
        'repayment_frequency': request.form.getlist('repayment_frequency[]'),
        'security_description': request.form.getlist('security_description[]'),
        'notes': request.form.getlist('financing_notes[]')
    }

    financing_count = max(
        (len(values) for values in financing_fields.values()),
        default=0
    )

    allowed_financing_types = {
        'business_loan', 'overdraft', 'asset_finance',
        'vehicle_finance', 'mortgage', 'other'
    }

    allowed_repayment_frequencies = {
        'weekly', 'fortnightly', 'monthly', 'quarterly', 'other'
    }

    for index in range(financing_count):

        row = {
            field: values[index].strip() if index < len(values) else ''
            for field, values in financing_fields.items()
        }

        if not any(row.values()):
            continue

        if row['financing_type'] not in allowed_financing_types:
            return None, 'Select a valid financing type for every financing arrangement.'

        if not row['lender_name']:
            return None, 'Enter the lender name for every financing arrangement.'

        if not row['original_amount']:
            return None, 'Enter the original amount for every financing arrangement.'

        original_amount, error = parse_optional_decimal(
            row['original_amount'],
            'financing original amount',
            Decimal('0')
        )

        if error or original_amount is None or original_amount <= 0:
            return None, error or 'The original financing amount must be greater than zero.'

        outstanding_amount, error = parse_optional_decimal(
            row['outstanding_amount'],
            'financing outstanding amount'
        )

        if error:
            return None, error

        if (
            outstanding_amount is not None
            and outstanding_amount > original_amount
        ):
            return None, 'The outstanding financing amount cannot exceed the original amount.'

        interest_rate, error = parse_optional_decimal(
            row['interest_rate'],
            'financing interest rate',
            Decimal('0'),
            Decimal('100')
        )

        if error:
            return None, error

        monthly_installment, error = parse_optional_decimal(
            row['monthly_installment'],
            'financing monthly instalment'
        )

        if error:
            return None, error

        start_date, error = parse_optional_date(
            row['start_date'], 'financing start date'
        )

        if error:
            return None, error

        end_date, error = parse_optional_date(
            row['end_date'], 'financing end date'
        )

        if error:
            return None, error

        if start_date and end_date and end_date < start_date:
            return None, 'A financing end date cannot be earlier than its start date.'

        repayment_frequency = row['repayment_frequency'] or None

        if (
            repayment_frequency
            and repayment_frequency not in allowed_repayment_frequencies
        ):
            return None, 'Select a valid financing repayment frequency.'

        configuration['financing'].append({
            'financing_type': row['financing_type'],
            'lender_name': row['lender_name'],
            'agreement_reference': row['agreement_reference'] or None,
            'original_amount': original_amount,
            'outstanding_amount': outstanding_amount,
            'interest_rate': interest_rate,
            'monthly_installment': monthly_installment,
            'start_date': start_date,
            'end_date': end_date,
            'repayment_frequency': repayment_frequency,
            'security_description': row['security_description'] or None,
            'notes': row['notes'] or None
        })

    # <Bank Accounts>

    bank_fields = {
        'bank_name': request.form.getlist('bank_name[]'),
        'account_holder': request.form.getlist('account_holder[]'),
        'account_number': request.form.getlist('account_number[]'),
        'account_type': request.form.getlist('bank_account_type[]'),
        'branch_code': request.form.getlist('branch_code[]'),
        'swift_code': request.form.getlist('swift_code[]'),
        'currency_code': request.form.getlist('currency_code[]')
    }

    bank_count = max(
        (len(values) for values in bank_fields.values()),
        default=0
    )

    allowed_bank_types = {
        'current', 'savings', 'transmission', 'credit_card', 'other'
    }

    allowed_currencies = {'ZAR', 'USD', 'EUR', 'GBP'}

    default_indexes = set()

    for index in range(bank_count):
        if request.form.get(f'bank_is_default_{index}') == '1':
            default_indexes.add(index)

    if len(default_indexes) > 1:
        return None, 'Only one bank account can be selected as the default.'

    for index in range(bank_count):

        row = {
            field: values[index].strip() if index < len(values) else ''
            for field, values in bank_fields.items()
        }

        if not any(row.values()):
            continue

        if not row['bank_name']:
            return None, 'Enter the bank name for every bank account.'

        if not row['account_holder']:
            return None, 'Enter the account holder for every bank account.'

        if not row['account_number']:
            return None, 'Enter the account number for every bank account.'

        if row['account_type'] not in allowed_bank_types:
            return None, 'Select a valid bank account type.'

        currency_code = (row['currency_code'] or 'ZAR').upper()

        if currency_code not in allowed_currencies:
            return None, 'Select a valid bank account currency.'

        configuration['bank_accounts'].append({
            'bank_name': row['bank_name'],
            'account_holder': row['account_holder'],
            'account_number': row['account_number'],
            'account_type': row['account_type'],
            'branch_code': row['branch_code'] or None,
            'swift_code': row['swift_code'] or None,
            'currency_code': currency_code,
            'is_default': index in default_indexes
        })

    if default_indexes:
        for index in default_indexes:
            if index >= bank_count:
                return None, 'A selected default bank account does not exist.'

            if not any(
                bank_fields[field][index].strip()
                for field in bank_fields
                if index < len(bank_fields[field])
            ):
                return None, 'The selected default bank account is empty.'

    return configuration, None


# <Save Company Configuration>

def save_company_configuration(cursor, company_id, configuration):

    # <Save Customer and Supplier Payment Terms>

    for term in configuration['payment_terms']:

        cursor.execute(
            """
            INSERT INTO company_payment_terms (
                company_id,
                party_type,
                term_name,
                credit_days,
                early_payment_discount_percent,
                early_payment_discount_days,
                description,
                is_default,
                term_status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                company_id,
                term['party_type'],
                term['term_name'],
                term['credit_days'],
                term['discount_percent'],
                term['discount_days'],
                term['description'],
                1,
                'active'
            )
        )

    # <Save Financing Arrangements>

    for financing in configuration['financing']:

        cursor.execute(
            """
            INSERT INTO company_financing (
                company_id,
                financing_type,
                lender_name,
                agreement_reference,
                original_amount,
                outstanding_amount,
                interest_rate,
                monthly_installment,
                start_date,
                end_date,
                repayment_frequency,
                security_description,
                financing_status,
                notes
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                company_id,
                financing['financing_type'],
                financing['lender_name'],
                financing['agreement_reference'],
                financing['original_amount'],
                financing['outstanding_amount'],
                financing['interest_rate'],
                financing['monthly_installment'],
                financing['start_date'],
                financing['end_date'],
                financing['repayment_frequency'],
                financing['security_description'],
                'active',
                financing['notes']
            )
        )

    # <Save Bank Accounts>

    for bank in configuration['bank_accounts']:

        cursor.execute(
            """
            INSERT INTO company_bank_accounts (
                company_id,
                bank_name,
                account_holder,
                account_number,
                account_type,
                branch_code,
                swift_code,
                currency_code,
                is_default,
                account_status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                company_id,
                bank['bank_name'],
                bank['account_holder'],
                bank['account_number'],
                bank['account_type'],
                bank['branch_code'],
                bank['swift_code'],
                bank['currency_code'],
                1 if bank['is_default'] else 0,
                'active'
            )
        )

    # <Save VAT Settings>

    vat = configuration['vat']

    cursor.execute(
        """
        INSERT INTO company_vat_settings (
            company_id,
            vat_registered,
            vat_number,
            vat_method,
            vat_period_frequency
        )
        VALUES (%s, %s, %s, %s, %s)
        """,
        (
            company_id,
            vat['vat_registered'],
            vat['vat_number'],
            vat['vat_method'],
            vat['vat_period_frequency']
        )
    )

    # <Save Payroll Settings>

    payroll = configuration['payroll']

    cursor.execute(
        """
        INSERT INTO company_payroll_settings (
            company_id,
            payroll_required,
            payroll_frequency
        )
        VALUES (%s, %s, %s)
        """,
        (
            company_id,
            payroll['payroll_required'],
            payroll['payroll_frequency']
        )
    )


# ============================================================
# DEFAULT CHART OF ACCOUNTS
# ============================================================

def create_default_chart_of_accounts(cursor, company_id):

    default_accounts = [
        # Assets
        ('1000', 'Cash', 'Asset', 'Current Asset'),
        ('1010', 'Bank', 'Asset', 'Current Asset'),
        ('1100', 'Accounts Receivable', 'Asset', 'Current Asset'),
        ('1200', 'Inventory', 'Asset', 'Current Asset'),
        ('1300', 'VAT Input', 'Asset', 'Current Asset'),
        ('1310', 'Deferred VAT Input', 'Asset', 'Current Asset'),
        ('1500', 'Equipment', 'Asset', 'Non-current Asset'),
        ('1510', 'Accumulated Depreciation', 'Asset', 'Contra Asset'),
        ('2000', 'Accounts Payable', 'Liability', 'Current Liability'),
        ('2050', 'Goods Received Not Invoiced', 'Liability', 'Current Liability'),
        ('2100', 'VAT Output', 'Liability', 'Current Liability'),
        ('2110', 'Deferred VAT Output', 'Liability', 'Current Liability'),
        ('2200', 'PAYE Payable', 'Liability', 'Current Liability'),
        ('2300', 'UIF Payable', 'Liability', 'Current Liability'),
        ('2400', 'SDL Payable', 'Liability', 'Current Liability'),
        ('2500', 'Loans Payable', 'Liability', 'Long-term Liability'),
        ('2550', 'Net Wages Payable', 'Liability', 'Current Liability'),
        ('2560', 'Manual Payroll Deductions Payable', 'Liability', 'Current Liability'),
        ('3000', "Owner's Capital", 'Equity', 'Capital'),
        ('3100', "Owner's Drawings", 'Equity', 'Drawings'),
        ('3200', 'Retained Earnings', 'Equity', 'Retained Earnings'),
        ('4000', 'Sales Revenue', 'Income', 'Operating Income'),
        ('4100', 'Service Revenue', 'Income', 'Operating Income'),
        ('4200', 'Other Income', 'Income', 'Other Income'),
        ('5000', 'Cost of Sales', 'Expense', 'Direct Expense'),
        ('5100', 'Salaries and Wages', 'Expense', 'Operating Expense'),
        ('5200', 'Rent Expense', 'Expense', 'Operating Expense'),
        ('5300', 'Electricity and Water', 'Expense', 'Operating Expense'),
        ('5400', 'Internet and Telephone', 'Expense', 'Operating Expense'),
        ('5500', 'Advertising', 'Expense', 'Operating Expense'),
        ('5600', 'Transport and Fuel', 'Expense', 'Operating Expense'),
        ('5700', 'Office Supplies', 'Expense', 'Operating Expense'),
        ('5800', 'Bank Charges', 'Expense', 'Operating Expense'),
        ('5900', 'Depreciation Expense', 'Expense', 'Operating Expense')
    ]

    cursor.executemany(
        """
        INSERT IGNORE INTO accounts (
            company_id,
            account_code,
            account_name,
            account_type,
            account_subtype,
            is_system_account
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        [
            (company_id, code, name, account_type, subtype, True)
            for code, name, account_type, subtype in default_accounts
        ]
    )


# ============================================================
# AVAILABLE PUBLIC ACCOUNT TYPES
# ============================================================

ACCOUNT_TYPES = {
    'business-owner': 'Business Owner',
    'accountant': 'Accountant / Bookkeeper',
    'individual-taxpayer': 'Individual Taxpayer',
    'service-provider': 'Service Provider',
}


# ============================================================
# HOME PAGE
# ============================================================

@app.route('/')
def home():
    return render_template('index.html')


# ============================================================
# REGISTRATION PAGE
# ============================================================

@app.route('/register')
def register():
    return render_template('register.html')


# ============================================================
# SIGN UP PAGE
# ============================================================

@app.route('/signup', methods=['GET', 'POST'])
def signup():

    account_type = request.args.get('type', 'business-owner')

    if account_type not in ACCOUNT_TYPES:
        return redirect(url_for('register'))

    if request.method == 'POST':
        return redirect(url_for('login'))

    return render_template(
        'signup.html',
        account_type=account_type,
        label=ACCOUNT_TYPES[account_type]
    )


# ============================================================
# LOGIN
# ============================================================

@app.route('/login', methods=['GET', 'POST'])
def login():

    if request.method == 'POST':

        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        connection = None
        cursor = None

        try:
            connection = get_db_connection()
            cursor = connection.cursor(dictionary=True)

            cursor.execute(
                """
                SELECT
                    users.user_id,
                    users.first_name,
                    users.last_name,
                    users.email,
                    users.password_hash,
                    roles.role_name
                FROM users
                INNER JOIN user_roles
                    ON users.user_id = user_roles.user_id
                INNER JOIN roles
                    ON user_roles.role_id = roles.role_id
                WHERE users.email = %s
                AND users.account_status = 'active'
                """,
                (email,)
            )

            user = cursor.fetchall()

            if not user:
                flash("Invalid email or password.", "error")
                return redirect(url_for('login'))

            valid_user = None

            for account in user:
                if check_password_hash(account['password_hash'], password):
                    valid_user = account
                    break

            if not valid_user:
                flash("Invalid email or password.", "error")
                return redirect(url_for('login'))

            session.clear()

            session['user_id'] = valid_user['user_id']
            session['first_name'] = valid_user['first_name']
            session['last_name'] = valid_user['last_name']
            session['email'] = valid_user['email']
            session['role'] = valid_user['role_name']

            session.permanent = True

            if valid_user['role_name'] == 'Business Owner':
                return redirect(url_for('business_owner_dashboard'))

            elif valid_user['role_name'] == 'Accountant / Bookkeeper':
                return redirect(url_for('accountant_dashboard'))

            elif valid_user['role_name'] == 'Individual Taxpayer':
                return redirect(url_for('individual_taxpayer_dashboard'))

            elif valid_user['role_name'] == 'Service Provider':
                return redirect(url_for('service_provider_dashboard'))

            elif valid_user['role_name'] == 'Employee':
                return redirect(url_for('my_payslips'))

            else:
                session.clear()
                flash("Your account role is not recognised.", "error")
                return redirect(url_for('login'))

        finally:
            cursor.close()
            connection.close()

    return render_template('login.html')


# ============================================================
# LOGOUT
# ============================================================

@app.route('/logout')
def logout():
    session.clear()

    flash("You have successfully logged out.", "login_success")

    return redirect(url_for('login'))


# ============================================================
# BUSINESS OWNER REGISTRATION
# ============================================================

@app.route('/businessOwner_register', methods=['GET', 'POST'])
def businessOwner_register():

    if request.method == 'POST':

        connection = None
        cursor = None

        try:

            first_name = request.form.get('first_name', '').strip()
            surname = request.form.get('surname', '').strip()
            id_number = request.form.get('id_number', '').strip()
            mobile = request.form.get('mobile', '').strip()
            email = request.form.get('email', '').strip().lower()

            trading_name = request.form.get('trading_name', '').strip()
            registered_name = request.form.get('registered_name', '').strip()

            registration_number = request.form.get(
                'registration_number', ''
            ).strip() or None

            business_type = request.form.get('business_type', '').strip()
            industry = request.form.get('industry', '').strip()

            nature_of_business = request.form.get(
                'nature_of_business', ''
            ).strip() or None

            business_email = request.form.get(
                'business_email', ''
            ).strip().lower()

            business_phone = request.form.get(
                'business_phone', ''
            ).strip()

            physical_address = request.form.get(
                'physical_address', ''
            ).strip()

            city = request.form.get('city', '').strip()
            province = request.form.get('province', '').strip()

            postal_address = request.form.get(
                'postal_address', ''
            ).strip() or None

            website = request.form.get('website', '').strip() or None

            income_tax = request.form.get(
                'income_tax', ''
            ).strip() or None

            vat_registered = request.form.get(
                'vat_registered', ''
            ).strip()

            vat_number = request.form.get(
                'vat_number', ''
            ).strip() or None

            paye_number = request.form.get(
                'paye_number', ''
            ).strip() or None

            uif_number = request.form.get(
                'uif_number', ''
            ).strip() or None

            sdl_number = request.form.get(
                'sdl_number', ''
            ).strip() or None

            employees = request.form.get('employees', '').strip()
            start_date = request.form.get('start_date', '').strip()

            financial_year = request.form.get(
                'financial_year', ''
            ).strip()

            payroll_required = request.form.get(
                'payroll_required', ''
            ).strip()

            password = request.form.get('password', '')
            confirm_password = request.form.get('confirm_password', '')

            terms = request.form.get('terms')
            privacy = request.form.get('privacy')

            directors, owners, people_error = get_company_people_from_form()

            if people_error:
                flash(people_error, 'error')
                return render_template('businessOwner_register.html')

            configuration, configuration_error = get_company_configuration_from_form()

            if configuration_error:
                flash(configuration_error, 'error')
                return render_template('businessOwner_register.html')

            required_fields = [
                first_name, surname, id_number, mobile, email,
                trading_name, registered_name, business_type,
                industry, business_email, business_phone,
                physical_address, city, province, vat_registered,
                employees, start_date, financial_year,
                payroll_required, password, confirm_password
            ]

            if not all(required_fields):
                flash('Please complete all required fields.', 'error')
                return render_template('businessOwner_register.html')

            if not re.fullmatch(r'\d{13}', id_number):
                flash('Enter a valid 13-digit South African ID number.', 'error')
                return render_template('businessOwner_register.html')

            if not re.fullmatch(r'\d{10}', mobile):
                flash('Enter a valid 10-digit mobile number.', 'error')
                return render_template('businessOwner_register.html')

            email_pattern = r'[^@\s]+@[^@\s]+\.[^@\s]+'

            if not re.fullmatch(email_pattern, email):
                flash('Enter a valid personal email address.', 'error')
                return render_template('businessOwner_register.html')

            if not re.fullmatch(email_pattern, business_email):
                flash('Enter a valid business email address.', 'error')
                return render_template('businessOwner_register.html')

            if not re.fullmatch(r'\d{10}', business_phone):
                flash('Enter a valid 10-digit business contact number.', 'error')
                return render_template('businessOwner_register.html')

            if not valid_password(password):
                flash(
                    'Password must contain at least 8 characters, '
                    'a letter, a number and a special character.',
                    'error'
                )
                return render_template('businessOwner_register.html')

            if password != confirm_password:
                flash('Passwords do not match.', 'error')
                return render_template('businessOwner_register.html')

            if terms != 'accepted' or privacy != 'accepted':
                flash(
                    'You must accept the Terms and Conditions and Privacy Policy.',
                    'error'
                )
                return render_template('businessOwner_register.html')

            allowed_business_types = {
                'Sole Proprietor', 'Partnership', 'Private Company',
                'Public Company', 'Non-Profit Company',
                'Close Corporation', 'Other'
            }

            if business_type not in allowed_business_types:
                flash('Select a valid business type.', 'error')
                return render_template('businessOwner_register.html')

            allowed_industries = {
                'Retail', 'Construction', 'Manufacturing',
                'Technology', 'Agriculture', 'Transport',
                'Hospitality', 'Professional Services', 'Other'
            }

            if industry not in allowed_industries:
                flash('Select a valid industry.', 'error')
                return render_template('businessOwner_register.html')

            try:
                employees = int(employees)

                if employees < 0:
                    raise ValueError

            except ValueError:
                flash('Enter a valid number of employees.', 'error')
                return render_template('businessOwner_register.html')

            try:
                business_start_date = datetime.strptime(
                    start_date, '%Y-%m-%d'
                ).date()

            except ValueError:
                flash('Enter a valid business start date.', 'error')
                return render_template('businessOwner_register.html')

            allowed_months = {
                'January', 'February', 'March', 'April',
                'May', 'June', 'July', 'August',
                'September', 'October', 'November', 'December'
            }

            if financial_year not in allowed_months:
                flash('Select a valid financial year-end month.', 'error')
                return render_template('businessOwner_register.html')

            accepted_at = datetime.now()
            password_hash = generate_password_hash(password)

            connection = get_db_connection()
            cursor = connection.cursor()

            connection.start_transaction()

            duplicate_message = check_existing_user(
                cursor,
                email,
                id_number
            )

            if duplicate_message:
                connection.rollback()
                flash(duplicate_message, 'error')
                return render_template('businessOwner_register.html')

            if registration_number:

                cursor.execute(
                    """
                    SELECT company_id
                    FROM companies
                    WHERE registration_number = %s
                    """,
                    (registration_number,)
                )

                if cursor.fetchone():
                    connection.rollback()

                    flash(
                        'This company registration number is already registered.',
                        'error'
                    )

                    return render_template('businessOwner_register.html')

            role_id = get_role_id(cursor, 'Business Owner')

            cursor.execute(
                """
                INSERT INTO users (
                    first_name, last_name, email, phone_number,
                    identity_type, identity_number, password_hash,
                    account_status, terms_accepted_at, privacy_accepted_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    first_name, surname, email, mobile,
                    'SA_ID', id_number, password_hash,
                    'active', accepted_at, accepted_at
                )
            )

            user_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO companies (
                    registered_name, trading_name, registration_number,
                    business_type, industry, nature_of_business,
                    business_email, business_phone, physical_address,
                    city, province, postal_address, website,
                    income_tax_number, vat_registered, vat_number,
                    paye_number, uif_number, sdl_number,
                    number_of_employees, created_by_user_id,
                    business_start_date, financial_year_end_month,
                    payroll_required
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    registered_name, trading_name, registration_number,
                    business_type, industry, nature_of_business,
                    business_email, business_phone, physical_address,
                    city, province, postal_address, website,
                    income_tax, vat_registered, vat_number,
                    paye_number, uif_number, sdl_number,
                    employees, user_id, business_start_date,
                    financial_year, payroll_required
                )
            )

            company_id = cursor.lastrowid

            save_company_people(cursor, company_id, directors, owners)

            save_company_configuration(
                cursor, company_id, configuration
            )

            create_default_chart_of_accounts(cursor, company_id)

            cursor.execute(
                """
                INSERT INTO user_roles (user_id, role_id)
                VALUES (%s, %s)
                """,
                (user_id, role_id)
            )

            cursor.execute(
                """
                INSERT INTO company_users (
                    user_id, company_id, membership_status,
                    invited_by_user_id
                )
                VALUES (%s, %s, %s, %s)
                """,
                (user_id, company_id, 'active', user_id)
            )

            cursor.execute(
                """
                INSERT INTO user_company_roles (
                    user_id, company_id, role_id, assigned_by_user_id
                )
                VALUES (%s, %s, %s, %s)
                """,
                (user_id, company_id, role_id, user_id)
            )

            connection.commit()

            flash(
                'Your Business Owner account and company have been created successfully.',
                'login_success'
            )

            return redirect(url_for('login'))

        except Error as e:

            if connection:
                connection.rollback()

            print('Business Owner database error:', e)

            flash(
                'Business Owner registration could not be completed. '
                'Please check your information and try again.',
                'error'
            )

        except Exception as e:

            if connection:
                connection.rollback()

            print('Business Owner registration error:', e)

            flash(
                'Business Owner registration could not be completed. '
                'Please try again.',
                'error'
            )

        finally:

            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    return render_template('businessOwner_register.html')


# ============================================================
# ACCOUNTANT / BOOKKEEPER REGISTRATION
# ============================================================

@app.route('/accountantBookkeeper_register', methods=['GET', 'POST'])
def accountantBookkeeper_register():

    if request.method == 'POST':

        connection = None
        cursor = None

        try:

            first_name = request.form.get('first_name', '').strip()
            surname = request.form.get('surname', '').strip()
            id_number = request.form.get('id_number', '').strip()
            mobile = request.form.get('mobile', '').strip()
            email = request.form.get('email', '').strip().lower()
            address = request.form.get('address', '').strip()

            professional_role = request.form.get('professional_role', '')
            qualification = request.form.get('qualification', '')
            qualification_name = request.form.get(
                'qualification_name', ''
            ).strip()

            institution = request.form.get('institution', '').strip()
            completion_year = request.form.get('completion_year', '')

            professional_body = request.form.get('professional_body', '')
            membership_number = request.form.get(
                'membership_number', ''
            ).strip()

            professional_status = request.form.get('professional_status', '')

            experience = request.form.get('experience', '')
            current_employer = request.form.get(
                'current_employer', ''
            ).strip()

            job_title = request.form.get('job_title', '').strip()

            services = request.form.getlist('services')

            password = request.form.get('password', '')
            confirm_password = request.form.get('confirm_password', '')

            terms = request.form.get('terms')
            privacy = request.form.get('privacy')
            verification_consent = request.form.get('verification_consent')

            if not all([
                first_name, surname, id_number, mobile, email, address,
                professional_role, qualification, qualification_name,
                institution, completion_year, experience,
                password, confirm_password
            ]):
                flash('Please complete all required fields.', 'error')
                return render_template('accountantBookkeeper_register.html')

            if not re.fullmatch(r'[0-9]{13}', id_number):
                flash(
                    'Enter a valid 13-digit South African ID number.',
                    'error'
                )
                return render_template('accountantBookkeeper_register.html')

            if not re.fullmatch(r'[0-9]{10}', mobile):
                flash('Enter a valid 10-digit mobile number.', 'error')
                return render_template('accountantBookkeeper_register.html')

            if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
                flash('Enter a valid email address.', 'error')
                return render_template('accountantBookkeeper_register.html')

            if not valid_password(password):
                flash(
                    'Password must contain at least 8 characters, '
                    'a letter, a number and a special character.',
                    'error'
                )
                return render_template('accountantBookkeeper_register.html')

            if password != confirm_password:
                flash('Passwords do not match.', 'error')
                return render_template('accountantBookkeeper_register.html')

            if terms != 'accepted' or privacy != 'accepted' \
                    or verification_consent != 'accepted':

                flash(
                    'Please accept all required terms and consents.',
                    'error'
                )

                return render_template('accountantBookkeeper_register.html')

            try:
                completion_year = int(completion_year)

            except ValueError:
                flash(
                    'Enter a valid qualification completion year.',
                    'error'
                )
                return render_template('accountantBookkeeper_register.html')

            if completion_year < 1950 or completion_year > 2099:
                flash(
                    'Enter a valid qualification completion year.',
                    'error'
                )
                return render_template('accountantBookkeeper_register.html')

            allowed_services = {
                'Bookkeeping', 'Cashbook Management',
                'Accounts Payable and Receivable', 'Financial Reporting',
                'Journal Entries', 'Financial Statements',
                'Payroll Management', 'Tax Administration',
                'Account Reconciliation'
            }

            if not set(services).issubset(allowed_services):
                flash('Invalid accounting service selection.', 'error')
                return render_template('accountantBookkeeper_register.html')

            accepted_at = datetime.now()
            password_hash = generate_password_hash(password)

            connection = get_db_connection()
            cursor = connection.cursor()

            connection.start_transaction()

            duplicate_message = check_existing_user(
                cursor,
                email,
                id_number
            )

            if duplicate_message:
                connection.rollback()
                flash(duplicate_message, 'error')
                return render_template('accountantBookkeeper_register.html')

            role_id = get_role_id(cursor, 'Accountant / Bookkeeper')

            cursor.execute(
                """
                INSERT INTO users (
                    first_name, last_name, email, phone_number,
                    identity_type, identity_number, password_hash,
                    account_status, terms_accepted_at, privacy_accepted_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    first_name,
                    surname,
                    email,
                    mobile,
                    'SA_ID',
                    id_number,
                    password_hash,
                    'active',
                    accepted_at,
                    accepted_at
                )
            )

            user_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO accountant_profiles (
                    user_id, residential_address, professional_role,
                    qualification, qualification_name, institution,
                    completion_year, professional_body, membership_number,
                    professional_status, experience, current_employer,
                    job_title, verification_consent_at,
                    terms_accepted_at, privacy_accepted_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    user_id,
                    address,
                    professional_role,
                    qualification,
                    qualification_name,
                    institution,
                    completion_year,
                    professional_body or None,
                    membership_number or None,
                    professional_status or None,
                    experience,
                    current_employer or None,
                    job_title or None,
                    accepted_at,
                    accepted_at,
                    accepted_at
                )
            )

            for service in services:

                cursor.execute(
                    """
                    INSERT INTO accountant_services (
                        user_id,
                        service_name
                    )
                    VALUES (%s, %s)
                    """,
                    (user_id, service)
                )

            cursor.execute(
                """
                INSERT INTO user_roles (user_id, role_id)
                VALUES (%s, %s)
                """,
                (user_id, role_id)
            )

            connection.commit()

            flash(
                'Your Accountant / Bookkeeper account has been created successfully.',
                'login_success'
            )

            return redirect(url_for('login'))

        except Error as e:

            if connection:
                connection.rollback()

            print('Accountant registration database error:', e)

            flash(
                'Registration could not be completed. Please check your information and try again.',
                'error'
            )

        except Exception as e:

            if connection:
                connection.rollback()

            print('Accountant registration error:', e)

            flash('Registration could not be completed. Please try again.', 'error')

        finally:

            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    return render_template('accountantBookkeeper_register.html')


# ============================================================
# INDIVIDUAL TAXPAYER REGISTRATION
# ============================================================

@app.route('/individualTaxpayer_register', methods=['GET', 'POST'])
def individualTaxpayer_register():

    if request.method == 'POST':

        first_name = request.form.get('first_name', '').strip()
        surname = request.form.get('surname', '').strip()

        identity_type = request.form.get(
            'identity_type', ''
        ).strip()

        identity_number = request.form.get(
            'identity_number', ''
        ).strip()

        date_of_birth = request.form.get(
            'date_of_birth', ''
        ).strip()

        mobile = request.form.get('mobile', '').strip()
        email = request.form.get('email', '').strip().lower()
        address = request.form.get('address', '').strip()
        city = request.form.get('city', '').strip()
        province = request.form.get('province', '').strip()

        tax_reference = request.form.get(
            'tax_reference', ''
        ).strip() or None

        taxpayer_type = request.form.get(
            'taxpayer_type', ''
        ).strip()

        employment_status = request.form.get(
            'employment_status', ''
        ).strip()

        additional_information = request.form.get(
            'additional_information', ''
        ).strip()

        income_sources = request.form.getlist('income_sources')
        tax_services = request.form.getlist('tax_services')

        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        terms = request.form.get('terms')
        privacy = request.form.get('privacy')
        information_consent = request.form.get('information_consent')

        required_fields = [
            first_name,
            surname,
            identity_type,
            identity_number,
            date_of_birth,
            mobile,
            email,
            address,
            city,
            province,
            taxpayer_type,
            employment_status,
            password,
            confirm_password
        ]

        if not all(required_fields):
            flash('Please complete all required fields.', 'error')
            return render_template('individualTaxpayer_register.html')

        if identity_type == 'SA_ID':
            if not re.fullmatch(r'\d{13}', identity_number):
                flash(
                    'Please enter a valid 13-digit South African ID number.',
                    'error'
                )
                return render_template('individualTaxpayer_register.html')

        elif identity_type == 'PASSPORT':
            if not re.fullmatch(r'[A-Za-z0-9-]{3,30}', identity_number):
                flash('Please enter a valid passport number.', 'error')
                return render_template('individualTaxpayer_register.html')

        else:
            flash('Please select a valid identity type.', 'error')
            return render_template('individualTaxpayer_register.html')

        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            flash('Please enter a valid email address.', 'error')
            return render_template('individualTaxpayer_register.html')

        if not re.fullmatch(r'\d{10}', mobile):
            flash('Please enter a valid 10-digit mobile number.', 'error')
            return render_template('individualTaxpayer_register.html')

        try:

            dob = datetime.strptime(
                date_of_birth,
                '%Y-%m-%d'
            ).date()

            if dob >= date.today():
                flash('Please enter a valid date of birth.', 'error')
                return render_template('individualTaxpayer_register.html')

        except ValueError:
            flash('Please enter a valid date of birth.', 'error')
            return render_template('individualTaxpayer_register.html')

        if not valid_password(password):
            flash(
                'Password must contain at least 8 characters, '
                'a letter, a number and a special character.',
                'error'
            )
            return render_template('individualTaxpayer_register.html')

        if password != confirm_password:
            flash('Passwords do not match.', 'error')
            return render_template('individualTaxpayer_register.html')

        allowed_taxpayer_types = {
            'Individual',
            'Provisional Taxpayer',
            'Both'
        }

        allowed_employment_statuses = {
            'Employed',
            'Self-employed',
            'Unemployed',
            'Student',
            'Retired',
            'Other'
        }

        allowed_income_sources = {
            'Salary',
            'Business',
            'Rental',
            'Investment',
            'Pension',
            'Other'
        }

        allowed_tax_services = {
            'Tax Status',
            'Document Requests',
            'SARS Queries',
            'Compliance Guidance',
            'Tax Return Assistance',
            'Tax Payment Information'
        }

        if taxpayer_type not in allowed_taxpayer_types:
            flash('Please select a valid taxpayer type.', 'error')
            return render_template('individualTaxpayer_register.html')

        if employment_status not in allowed_employment_statuses:
            flash('Please select a valid employment status.', 'error')
            return render_template('individualTaxpayer_register.html')

        if not set(income_sources).issubset(allowed_income_sources):
            flash('Invalid income source selection.', 'error')
            return render_template('individualTaxpayer_register.html')

        if not set(tax_services).issubset(allowed_tax_services):
            flash('Invalid tax service selection.', 'error')
            return render_template('individualTaxpayer_register.html')

        if terms != 'accepted' or privacy != 'accepted' \
                or information_consent != 'accepted':

            flash(
                'You must accept all required consent statements.',
                'error'
            )

            return render_template('individualTaxpayer_register.html')

        accepted_at = datetime.now()

        connection = None
        cursor = None

        try:

            connection = get_db_connection()
            cursor = connection.cursor()

            connection.start_transaction()

            duplicate_message = check_existing_user(
                cursor,
                email,
                identity_number
            )

            if duplicate_message:
                connection.rollback()
                flash(duplicate_message, 'error')
                return render_template('individualTaxpayer_register.html')

            role_id = get_role_id(cursor, 'Individual Taxpayer')
            password_hash = generate_password_hash(password)

            cursor.execute(
                """
                INSERT INTO users (
                    first_name,
                    last_name,
                    email,
                    phone_number,
                    identity_type,
                    identity_number,
                    password_hash,
                    account_status,
                    terms_accepted_at,
                    privacy_accepted_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    first_name,
                    surname,
                    email,
                    mobile,
                    identity_type,
                    identity_number,
                    password_hash,
                    'active',
                    accepted_at,
                    accepted_at
                )
            )

            user_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO individual_taxpayer_profiles (
                    user_id,
                    date_of_birth,
                    residential_address,
                    city,
                    province,
                    tax_reference,
                    taxpayer_type,
                    employment_status,
                    additional_information,
                    terms_accepted_at,
                    privacy_accepted_at,
                    information_consent_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    user_id,
                    dob,
                    address,
                    city,
                    province,
                    tax_reference,
                    taxpayer_type,
                    employment_status,
                    additional_information or None,
                    accepted_at,
                    accepted_at,
                    accepted_at
                )
            )

            for income in income_sources:

                cursor.execute(
                    """
                    INSERT INTO taxpayer_income_sources (
                        user_id,
                        income_source
                    )
                    VALUES (%s, %s)
                    """,
                    (user_id, income)
                )

            for service in tax_services:

                cursor.execute(
                    """
                    INSERT INTO taxpayer_services (
                        user_id, service_name
                    )
                    VALUES (%s, %s)
                    """,
                    (user_id, service)
                )

            cursor.execute(
                """
                INSERT INTO user_roles (user_id, role_id)
                VALUES (%s, %s)
                """,
                (user_id, role_id)
            )

            connection.commit()

            flash(
                'Your Individual Taxpayer account has been created successfully.',
                'login_success'
            )

            return redirect(url_for('login'))

        except Error as e:

            if connection:
                connection.rollback()

            print('Individual Taxpayer database error:', e)

            flash(
                'Registration could not be completed. Please try again.',
                'error'
            )

        except Exception as e:

            if connection:
                connection.rollback()

            print('Individual Taxpayer registration error:', e)

            flash('An unexpected error occurred. Please try again.', 'error')

        finally:

            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    return render_template('individualTaxpayer_register.html')


# ============================================================
# INDIVIDUAL TAXPAYER DASHBOARD
# ============================================================


@app.route('/individual-taxpayer/dashboard')
def individual_taxpayer_dashboard():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Individual Taxpayer':
        flash(
            'You do not have permission to access this dashboard.',
            'error'
        )
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        user_id = session['user_id']

        # Retrieve personal and taxpayer profile information
        cursor.execute(
            """
            SELECT
                u.first_name,
                u.last_name,
                u.email,
                u.phone_number,
                u.identity_type,
                u.identity_number,

                p.date_of_birth,
                p.residential_address,
                p.city,
                p.province,
                p.tax_reference,
                p.taxpayer_type,
                p.employment_status,
                p.additional_information,
                p.terms_accepted_at,
                p.privacy_accepted_at,
                p.information_consent_at

            FROM users u

            INNER JOIN individual_taxpayer_profiles p
                ON u.user_id = p.user_id

            WHERE u.user_id = %s
            """,
            (user_id,)
        )

        taxpayer = cursor.fetchone()

        if not taxpayer:
            flash(
                'Your taxpayer profile could not be found.',
                'error'
            )
            return redirect(url_for('login'))

        # Retrieve selected income sources
        cursor.execute(
            """
            SELECT income_source
            FROM taxpayer_income_sources
            WHERE user_id = %s
            ORDER BY income_source
            """,
            (user_id,)
        )

        taxpayer['income_sources'] = [
            row['income_source']
            for row in cursor.fetchall()
        ]

        # Retrieve selected tax services
        cursor.execute(
            """
            SELECT service_name
            FROM taxpayer_services
            WHERE user_id = %s
            ORDER BY service_name
            """,
            (user_id,)
        )

        taxpayer['tax_services'] = [
            row['service_name']
            for row in cursor.fetchall()
        ]

        return render_template(
            'individual_taxpayer_dashboard.html',
            first_name=taxpayer['first_name'] or 'User',
            last_name=taxpayer['last_name'] or '',
            email=taxpayer['email'] or '',
            taxpayer=taxpayer
        )

    except Error as e:

        print('Individual Taxpayer Dashboard Database Error:', e)

        flash(
            'Unable to load your taxpayer dashboard. Please try again.',
            'error'
        )

        return redirect(url_for('login'))

    finally:

        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


# ============================================================
# INDIVIDUAL TAXPAYER PROFILE
# ============================================================

@app.route(
    '/individual-taxpayer/profile',
    methods=['GET', 'POST']
)
def individual_taxpayer_profile():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Individual Taxpayer':

        flash(
            'You do not have permission to access this profile.',
            'error'
        )

        return redirect(url_for('login'))

    user_id = session['user_id']

    connection = None
    cursor = None

    allowed_income_sources = {
        'Salary',
        'Business',
        'Rental',
        'Investment',
        'Pension',
        'Other'
    }

    allowed_tax_services = {
        'Tax Status',
        'Document Requests',
        'SARS Queries',
        'Compliance Guidance',
        'Tax Return Assistance',
        'Tax Payment Information'
    }

    allowed_taxpayer_types = {
        'Individual',
        'Provisional Taxpayer',
        'Both'
    }

    allowed_employment_statuses = {
        'Employed',
        'Self-employed',
        'Unemployed',
        'Student',
        'Retired',
        'Other'
    }

    # --------------------------------------------------------
    # SAVE PROFILE CHANGES
    # --------------------------------------------------------

    if request.method == 'POST':

        first_name = request.form.get(
            'first_name', ''
        ).strip()

        surname = request.form.get(
            'surname', ''
        ).strip()

        identity_type = request.form.get(
            'identity_type', ''
        ).strip()

        identity_number = request.form.get(
            'identity_number', ''
        ).strip()

        mobile = request.form.get(
            'mobile', ''
        ).strip()

        email = request.form.get(
            'email', ''
        ).strip().lower()

        date_of_birth = request.form.get(
            'date_of_birth', ''
        ).strip()

        address = request.form.get(
            'address', ''
        ).strip()

        city = request.form.get(
            'city', ''
        ).strip()

        province = request.form.get(
            'province', ''
        ).strip()

        tax_reference = request.form.get(
            'tax_reference', ''
        ).strip() or None

        taxpayer_type = request.form.get(
            'taxpayer_type', ''
        ).strip()

        employment_status = request.form.get(
            'employment_status', ''
        ).strip()

        additional_information = request.form.get(
            'additional_information', ''
        ).strip() or None

        income_sources = request.form.getlist('income_sources')
        tax_services = request.form.getlist('tax_services')

        required_fields = [
            first_name,
            surname,
            identity_type,
            identity_number,
            mobile,
            email,
            date_of_birth,
            address,
            city,
            province,
            taxpayer_type,
            employment_status
        ]

        if not all(required_fields):

            flash(
                'Please complete all required profile fields.',
                'error'
            )

            return redirect(url_for('individual_taxpayer_profile'))

        if identity_type == 'SA_ID':

            if not re.fullmatch(r'\d{13}', identity_number):

                flash(
                    'Enter a valid 13-digit South African ID number.',
                    'error'
                )

                return redirect(url_for('individual_taxpayer_profile'))

        elif identity_type == 'PASSPORT':

            if not re.fullmatch(
                r'[A-Za-z0-9-]{3,30}',
                identity_number
            ):

                flash(
                    'Enter a valid passport number.',
                    'error'
                )

                return redirect(url_for('individual_taxpayer_profile'))

        else:

            flash('Select a valid identity type.', 'error')

            return redirect(url_for('individual_taxpayer_profile'))

        if not re.fullmatch(r'\d{10}', mobile):

            flash(
                'Enter a valid 10-digit mobile number.',
                'error'
            )

            return redirect(url_for('individual_taxpayer_profile'))

        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):

            flash(
                'Enter a valid email address.',
                'error'
            )

            return redirect(url_for('individual_taxpayer_profile'))

        try:

            dob = datetime.strptime(
                date_of_birth,
                '%Y-%m-%d'
            ).date()

            if dob >= date.today():
                raise ValueError

        except ValueError:

            flash(
                'Enter a valid date of birth.',
                'error'
            )

            return redirect(url_for('individual_taxpayer_profile'))

        if taxpayer_type not in allowed_taxpayer_types:

            flash('Select a valid taxpayer type.', 'error')

            return redirect(url_for('individual_taxpayer_profile'))

        if employment_status not in allowed_employment_statuses:

            flash('Select a valid employment status.', 'error')

            return redirect(url_for('individual_taxpayer_profile'))

        if not set(income_sources).issubset(allowed_income_sources):

            flash('Invalid income source selection.', 'error')

            return redirect(url_for('individual_taxpayer_profile'))

        if not set(tax_services).issubset(allowed_tax_services):

            flash('Invalid tax service selection.', 'error')

            return redirect(url_for('individual_taxpayer_profile'))

        try:

            connection = get_db_connection()
            cursor = connection.cursor(dictionary=True)

            connection.start_transaction()

            # Check that another user is not already using this email
            # or identification number.
            cursor.execute(
                """
                SELECT user_id
                FROM users
                WHERE (email = %s OR identity_number = %s)
                AND user_id != %s
                LIMIT 1
                """,
                (email, identity_number, user_id)
            )

            duplicate_user = cursor.fetchone()

            if duplicate_user:

                connection.rollback()

                flash(
                    'That email address or identification number '
                    'is already registered to another account.',
                    'error'
                )

                return redirect(url_for('individual_taxpayer_profile'))

            # Update the main user record
            cursor.execute(
                """
                UPDATE users
                SET
                    first_name = %s,
                    last_name = %s,
                    email = %s,
                    phone_number = %s,
                    identity_type = %s,
                    identity_number = %s
                WHERE user_id = %s
                """,
                (
                    first_name,
                    surname,
                    email,
                    mobile,
                    identity_type,
                    identity_number,
                    user_id
                )
            )

            # Update the taxpayer profile
            cursor.execute(
                """
                UPDATE individual_taxpayer_profiles
                SET
                    date_of_birth = %s,
                    residential_address = %s,
                    city = %s,
                    province = %s,
                    tax_reference = %s,
                    taxpayer_type = %s,
                    employment_status = %s,
                    additional_information = %s
                WHERE user_id = %s
                """,
                (
                    dob,
                    address,
                    city,
                    province,
                    tax_reference,
                    taxpayer_type,
                    employment_status,
                    additional_information,
                    user_id
                )
            )

            # Replace the saved income source selections
            cursor.execute(
                """
                DELETE FROM taxpayer_income_sources
                WHERE user_id = %s
                """,
                (user_id,)
            )

            for income in income_sources:

                cursor.execute(
                    """
                    INSERT INTO taxpayer_income_sources (
                        user_id,
                        income_source
                    )
                    VALUES (%s, %s)
                    """,
                    (user_id, income)
                )

            # Replace the saved tax service selections
            cursor.execute(
                """
                DELETE FROM taxpayer_services
                WHERE user_id = %s
                """,
                (user_id,)
            )

            for service in tax_services:

                cursor.execute(
                    """
                    INSERT INTO taxpayer_services (
                        user_id,
                        service_name
                    )
                    VALUES (%s, %s)
                    """,
                    (user_id, service)
                )

            connection.commit()

            # Keep the session details up to date
            session['first_name'] = first_name
            session['last_name'] = surname
            session['email'] = email

            flash(
                'Your taxpayer profile has been updated successfully.',
                'success'
            )

            return redirect(url_for('individual_taxpayer_profile'))

        except Error as e:

            if connection:
                connection.rollback()

            print('Individual Taxpayer Profile Database Error:', e)

            flash(
                'Your profile could not be updated. Please try again.',
                'error'
            )

        except Exception as e:

            if connection:
                connection.rollback()

            print('Individual Taxpayer Profile Error:', e)

            flash(
                'An unexpected error occurred while updating your profile.',
                'error'
            )

        finally:

            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    # --------------------------------------------------------
    # LOAD PROFILE INFORMATION
    # --------------------------------------------------------

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                u.first_name,
                u.last_name,
                u.email,
                u.phone_number,
                u.identity_type,
                u.identity_number,

                p.date_of_birth,
                p.residential_address,
                p.city,
                p.province,
                p.tax_reference,
                p.taxpayer_type,
                p.employment_status,
                p.additional_information,
                p.terms_accepted_at,
                p.privacy_accepted_at,
                p.information_consent_at

            FROM users u

            INNER JOIN individual_taxpayer_profiles p
                ON u.user_id = p.user_id

            WHERE u.user_id = %s
            """,
            (user_id,)
        )

        profile = cursor.fetchone()

        if not profile:

            flash(
                'Your taxpayer profile could not be found.',
                'error'
            )

            return redirect(url_for('individual_taxpayer_dashboard'))

        cursor.execute(
            """
            SELECT income_source
            FROM taxpayer_income_sources
            WHERE user_id = %s
            """,
            (user_id,)
        )

        income_sources = [
            row['income_source']
            for row in cursor.fetchall()
        ]

        cursor.execute(
            """
            SELECT service_name
            FROM taxpayer_services
            WHERE user_id = %s
            """,
            (user_id,)
        )

        tax_services = [
            row['service_name']
            for row in cursor.fetchall()
        ]

        return render_template(
            'individual_taxpayer_profile.html',
            profile=profile,
            income_sources=income_sources,
            tax_services=tax_services
        )

    except Error as e:

        print('Individual Taxpayer Profile Loading Error:', e)

        flash(
            'Unable to load your taxpayer profile.',
            'error'
        )

        return redirect(url_for('individual_taxpayer_dashboard'))

    finally:

        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()
# ============================================================
# INDIVIDUAL TAXPAYER TAX INFORMATION
# ============================================================

@app.route('/individual-taxpayer/tax-information')
def tax_information():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Individual Taxpayer':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                u.first_name,
                u.last_name,
                u.email,
                p.tax_reference,
                p.taxpayer_type,
                p.employment_status,
                p.additional_information,
                p.created_at
            FROM users u
            INNER JOIN individual_taxpayer_profiles p
                ON u.user_id = p.user_id
            WHERE u.user_id = %s
            LIMIT 1
        """, (session['user_id'],))

        taxpayer = cursor.fetchone()

        if not taxpayer:
            flash('Your taxpayer information could not be found.', 'error')
            return redirect(
                url_for('individual_taxpayer_dashboard')
            )

        return render_template(
            'tax_information.html',
            first_name=taxpayer['first_name'] or 'User',
            last_name=taxpayer['last_name'] or '',
            email=taxpayer['email'] or '',
            taxpayer=taxpayer
        )

    except Error as e:
        print('Tax Information Database Error:', e)

        flash(
            'Unable to load your tax information. Please try again.',
            'error'
        )

        return redirect(
            url_for('individual_taxpayer_dashboard')
        )

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

# ============================================================
# SERVICE PROVIDER REGISTRATION
# ============================================================

@app.route('/serviceProvider_register', methods=['GET', 'POST'])
def serviceProvider_register():

    if request.method == 'POST':

        connection = None
        cursor = None

        try:

            first_name = request.form.get('first_name', '').strip()
            surname = request.form.get('surname', '').strip()

            identity_type_form = request.form.get(
                'identity_type', ''
            ).strip()

            identity_number = request.form.get(
                'identity_number', ''
            ).strip()

            mobile = request.form.get('mobile', '').strip()
            email = request.form.get('email', '').strip().lower()

            identity_types = {
                'SA ID': 'SA_ID',
                'Passport': 'PASSPORT'
            }

            identity_type = identity_types.get(identity_type_form)

            provider_type = request.form.get('provider_type', '').strip()
            business_name = request.form.get('business_name', '').strip()
            trading_name = request.form.get(
                'trading_name', ''
            ).strip() or None

            registration_number = request.form.get(
                'registration_number', ''
            ).strip() or None

            business_email = request.form.get(
                'business_email', ''
            ).strip().lower() or None

            business_phone = request.form.get(
                'business_phone', ''
            ).strip() or None

            physical_address = request.form.get(
                'physical_address', ''
            ).strip()

            city = request.form.get('city', '').strip()
            province = request.form.get('province', '').strip()

            website = request.form.get(
                'website', ''
            ).strip() or None

            category = request.form.get('category', '').strip()
            services = request.form.get('services', '').strip()
            description = request.form.get('description', '').strip()
            experience = request.form.get('experience', '').strip()
            delivery_method = request.form.get(
                'delivery_method', ''
            ).strip()

            service_areas = request.form.get('service_areas', '').strip()

            operating_hours = request.form.get(
                'operating_hours', ''
            ).strip() or None

            password = request.form.get('password', '')
            confirm_password = request.form.get('confirm_password', '')

            terms = request.form.get('terms')
            privacy = request.form.get('privacy')

            verification_consent = request.form.get(
                'verification_consent'
            )

            required_fields = [
                first_name,
                surname,
                identity_type_form,
                identity_number,
                mobile,
                email,
                provider_type,
                business_name,
                physical_address,
                city,
                province,
                category,
                services,
                description,
                experience,
                delivery_method,
                service_areas,
                password,
                confirm_password
            ]

            if not all(required_fields):
                flash('Please complete all required fields.', 'error')
                return render_template('serviceProvider_register.html')

            if identity_type == 'SA_ID':
                if not re.fullmatch(r'\d{13}', identity_number):
                    flash(
                        'Enter a valid 13-digit South African ID number.',
                        'error'
                    )
                    return render_template('serviceProvider_register.html')

            elif identity_type == 'PASSPORT':

                if not re.fullmatch(r'[A-Za-z0-9]{3,30}', identity_number):
                    flash('Enter a valid passport number.', 'error')
                    return render_template('serviceProvider_register.html')

            else:
                flash('Select a valid identification type.', 'error')
                return render_template('serviceProvider_register.html')

            if not re.fullmatch(r'\d{10}', mobile):
                flash('Enter a valid 10-digit mobile number.', 'error')
                return render_template('serviceProvider_register.html')

            email_pattern = r'[^@\s]+@[^@\s]+\.[^@\s]+'

            if not re.fullmatch(email_pattern, email):
                flash('Enter a valid email address.', 'error')
                return render_template('serviceProvider_register.html')

            if business_email and not re.fullmatch(
                email_pattern, business_email
            ):
                flash('Enter a valid business email address.', 'error')
                return render_template('serviceProvider_register.html')

            if business_phone and not re.fullmatch(
                r'\d{10}', business_phone
            ):
                flash(
                    'Enter a valid 10-digit business contact number.',
                    'error'
                )
                return render_template('serviceProvider_register.html')

            if website and not re.match(
                r'^https?://',
                website,
                re.IGNORECASE
            ):
                flash(
                    'Website or social media links must start with http:// or https://.',
                    'error'
                )
                return render_template('serviceProvider_register.html')

            allowed_provider_types = {
                'registered_business', 'sole_proprietor',
                'informal_business', 'individual', 'partnership',
                'cooperative', 'non_profit', 'other'
            }

            if provider_type not in allowed_provider_types:
                flash('Select a valid service provider type.', 'error')
                return render_template('serviceProvider_register.html')

            allowed_categories = {
                'construction',
                'electrical',
                'plumbing',
                'cleaning',
                'repairs',
                'transport',
                'beauty',
                'catering',
                'technology',
                'education',
                'professional',
                'agriculture',
                'other'
            }

            if category not in allowed_categories:
                flash('Select a valid service category.', 'error')
                return render_template('serviceProvider_register.html')

            allowed_experience = {
                'less_than_1', '1_2', '3_5',
                '6_10', 'more_than_10'
            }

            if experience not in allowed_experience:
                flash('Select a valid experience option.', 'error')
                return render_template('serviceProvider_register.html')

            if delivery_method not in {'onsite', 'remote', 'both'}:
                flash(
                    'Select a valid service delivery method.',
                    'error'
                )
                return render_template('serviceProvider_register.html')

            if not valid_password(password):
                flash(
                    'Password must contain at least 8 characters, '
                    'a letter, a number and a special character.',
                    'error'
                )
                return render_template('serviceProvider_register.html')

            if password != confirm_password:
                flash('Passwords do not match.', 'error')
                return render_template('serviceProvider_register.html')

            if terms != 'yes' or privacy != 'yes' \
                    or verification_consent != 'yes':

                flash(
                    'You must accept all required terms and consents.',
                    'error'
                )

                return render_template('serviceProvider_register.html')

            accepted_at = datetime.now()
            password_hash = generate_password_hash(password)

            connection = get_db_connection()
            cursor = connection.cursor()

            connection.start_transaction()

            duplicate_message = check_existing_user(
                cursor,
                email,
                identity_number
            )

            if duplicate_message:
                connection.rollback()
                flash(duplicate_message, 'error')
                return render_template('serviceProvider_register.html')

            role_id = get_role_id(cursor, 'Service Provider')

            cursor.execute(
                """
                INSERT INTO users (
                    first_name, last_name, email, phone_number,
                    identity_type, identity_number, password_hash,
                    account_status, terms_accepted_at, privacy_accepted_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    first_name, surname, email, mobile,
                    identity_type, identity_number, password_hash,
                    'active', accepted_at, accepted_at
                )
            )

            user_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO service_provider_profiles (
                    user_id, provider_type, business_name, trading_name,
                    registration_number, business_email, business_phone,
                    physical_address, city, province, website, category,
                    services, description, experience, delivery_method,
                    service_areas, operating_hours, terms_accepted_at,
                    privacy_accepted_at, verification_consent_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                """,
                (
                    user_id, provider_type, business_name, trading_name,
                    registration_number, business_email, business_phone,
                    physical_address, city, province, website, category,
                    services, description, experience, delivery_method,
                    service_areas, operating_hours, accepted_at,
                    accepted_at, accepted_at
                )
            )

            cursor.execute(
                """
                INSERT INTO user_roles (user_id, role_id)
                VALUES (%s, %s)
                """,
                (user_id, role_id)
            )

            connection.commit()

            flash(
                'Your Service Provider account has been created successfully.',
                'login_success'
            )

            return redirect(url_for('login'))

        except Error as e:

            if connection:
                connection.rollback()

            print('Service Provider database error:', e)

            flash(
                'Service Provider registration could not be completed. '
                'Please check your information and try again.',
                'error'
            )

        except Exception as e:

            if connection:
                connection.rollback()

            print('Service Provider registration error:', e)

            flash(
                'Service Provider registration could not be completed. '
                'Please try again.',
                'error'
            )

        finally:

            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    return render_template('serviceProvider_register.html')


# ============================================================
# NOTIFICATION MANAGEMENT
# ============================================================

def get_notifications(user_id):

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT notification_id, title, message, is_read, created_at
            FROM notifications
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT 10
            """,
            (user_id,)
        )

        user_notifications = cursor.fetchall()

        cursor.execute(
            """
            SELECT COUNT(*) AS unread_count
            FROM notifications
            WHERE user_id = %s AND is_read = FALSE
        """, (user_id,))

        unread_count = cursor.fetchone()['unread_count']

        return user_notifications, unread_count

    finally:
        cursor.close()
        connection.close()


# ============================================================
# DISPLAY NOTIFICATIONS
# ============================================================

@app.route('/notifications')
def notifications():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    user_notifications, unread_count = get_notifications(
        session['user_id']
    )

    return render_template(
        'notifications.html',
        notifications=user_notifications,
        unread_count=unread_count
    )


# ============================================================
# MARK NOTIFICATION AS READ
# ============================================================

@app.route(
    '/notifications/read/<int:notification_id>',
    methods=['POST']
)
def mark_notification_read(notification_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        cursor.execute("""
            UPDATE notifications
            SET is_read = TRUE
            WHERE notification_id = %s
            AND user_id = %s
            """,
            (notification_id, session['user_id'])
        )

        connection.commit()

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for('notifications'))


# ============================================================
# TERMS AND CONDITIONS
# ============================================================

@app.route('/terms')
def terms():
    return render_template('terms.html')


# ============================================================
# PRIVACY POLICY
# ============================================================

@app.route('/privacy')
def privacy():
    return render_template('privacy.html')


# ============================================================
# FORGOT PASSWORD
# ============================================================

@app.route('/forgot_password')
def forgot_password():
    return render_template('forgot_password.html')


# ============================================================
# ACCOUNTANT / BOOKKEEPER DASHBOARD
# ============================================================

@app.route('/accountant/dashboard')
def accountant_dashboard():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Accountant / Bookkeeper':

        flash(
            'You do not have permission to access this dashboard.',
            'error'
        )

        return redirect(url_for('login'))

    return render_template('accountant_dashboard.html')


# ============================================================
# SERVICE PROVIDER DASHBOARD
# ============================================================

@app.route('/service-provider/dashboard')
def service_provider_dashboard():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Service Provider':

        flash(
            'You do not have permission to access this dashboard.',
            'error'
        )

        return redirect(url_for('login'))

    return render_template('service_provider_dashboard.html')


# ============================================================
# BUSINESS ACCOUNT MANAGEMENT
# ============================================================

def get_business_accounts(user_id):

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                companies.company_id,
                companies.registered_name,
                companies.trading_name,
                companies.registration_number,
                companies.business_type,
                companies.industry,
                companies.financial_year_end_month
            FROM companies
            INNER JOIN company_users
                ON companies.company_id = company_users.company_id
            WHERE company_users.user_id = %s
            AND company_users.membership_status = 'active'
            ORDER BY companies.company_id ASC
            """,
            (user_id,)
        )

        return cursor.fetchall()

    finally:
        cursor.close()
        connection.close()


# ============================================================
# BUSINESS OWNER DASHBOARD FINANCIAL DATA
# ============================================================


def get_business_dashboard_data(
    cursor,
    company_id,
    financial_year_end_month
):

    today = date.today()

    month_numbers = {
        'January': 1, 'February': 2, 'March': 3,
        'April': 4, 'May': 5, 'June': 6,
        'July': 7, 'August': 8, 'September': 9,
        'October': 10, 'November': 11, 'December': 12
    }

    financial_year_end = month_numbers.get(
        financial_year_end_month,
        12
    )

    if today.month <= financial_year_end:

        financial_year_start = date(
            today.year - 1,
            financial_year_end + 1 if financial_year_end < 12 else 1,
            1
        ) if financial_year_end < 12 else date(today.year, 1, 1)

    else:

        financial_year_start = date(
            today.year,
            financial_year_end + 1,
            1
        )


    # --------------------------------------------------------
    # CASH AND BANK BALANCES
    # --------------------------------------------------------

    cursor.execute(
        """
        SELECT
            a.account_code,
            COALESCE(
                SUM(
                    CASE
                        WHEN je.journal_entry_id IS NOT NULL
                        THEN jl.debit - jl.credit
                        ELSE 0
                    END
                ),
                0
            ) AS balance
        FROM accounts a
        LEFT JOIN journal_lines jl
            ON a.account_id = jl.account_id
        LEFT JOIN journal_entries je
            ON jl.journal_entry_id = je.journal_entry_id
            AND je.company_id = a.company_id
            AND je.entry_status = 'posted'
        WHERE a.company_id = %s
        AND a.account_code IN ('1000', '1010')
        AND a.account_status = 'active'
        GROUP BY a.account_code
        """,
        (company_id,)
    )

    cash_bank_rows = cursor.fetchall()

    cash_balance = 0
    bank_balance = 0

    for account in cash_bank_rows:

        balance = float(account['balance'] or 0)

        if account['account_code'] == '1000':
            cash_balance = balance

        elif account['account_code'] == '1010':
            bank_balance = balance

    # --------------------------------------------------------
    # CURRENT FINANCIAL YEAR INCOME AND EXPENSES
    # --------------------------------------------------------

    cursor.execute(
        """
        SELECT
            COALESCE(
                SUM(
                    CASE
                        WHEN a.account_type = 'Income'
                        THEN jl.credit - jl.debit
                        ELSE 0
                    END
                ),
                0
            ) AS total_income,
            COALESCE(
                SUM(
                    CASE
                        WHEN a.account_type = 'Expense'
                        THEN jl.debit - jl.credit
                        ELSE 0
                    END
                ),
                0
            ) AS total_expenses
        FROM journal_entries je
        INNER JOIN journal_lines jl
            ON je.journal_entry_id = jl.journal_entry_id
        INNER JOIN accounts a
            ON jl.account_id = a.account_id
        WHERE je.company_id = %s
        AND a.company_id = %s
        AND je.entry_status = 'posted'
        AND je.entry_date BETWEEN %s AND %s
        AND a.account_status = 'active'
    """, (
        company_id,
        company_id,
        financial_year_start,
        today
    ))

    financial_totals = cursor.fetchone()

    total_income = float(financial_totals['total_income'] or 0)
    total_expenses = float(financial_totals['total_expenses'] or 0)
    net_profit = total_income - total_expenses

    # --------------------------------------------------------
    # LAST SIX MONTHS FINANCIAL CHART
    # --------------------------------------------------------

    chart_start_month = today.month - 5
    chart_start_year = today.year

    while chart_start_month <= 0:

        chart_start_month += 12
        chart_start_year -= 1

    chart_start_date = date(
        chart_start_year,
        chart_start_month,
        1
    )

    cursor.execute(
        """
        SELECT
            YEAR(je.entry_date) AS transaction_year,
            MONTH(je.entry_date) AS transaction_month,
            COALESCE(
                SUM(
                    CASE
                        WHEN a.account_type = 'Income'
                        THEN jl.credit - jl.debit
                        ELSE 0
                    END
                ),
                0
            ) AS monthly_income,
            COALESCE(
                SUM(
                    CASE
                        WHEN a.account_type = 'Expense'
                        THEN jl.debit - jl.credit
                        ELSE 0
                    END
                ),
                0
            ) AS monthly_expenses
        FROM journal_entries je
        INNER JOIN journal_lines jl
            ON je.journal_entry_id = jl.journal_entry_id
        INNER JOIN accounts a
            ON jl.account_id = a.account_id
        WHERE je.company_id = %s
        AND a.company_id = %s
        AND je.entry_status = 'posted'
        AND je.entry_date BETWEEN %s AND %s
        AND a.account_status = 'active'

        GROUP BY
            YEAR(je.entry_date),
            MONTH(je.entry_date)

        ORDER BY
            transaction_year,
            transaction_month
    """, (
        company_id,
        company_id,
        chart_start_date,
        today
    ))

    monthly_rows = cursor.fetchall()
    monthly_lookup = {}

    for row in monthly_rows:

        key = (
            row['transaction_year'],
            row['transaction_month']
        )

        monthly_lookup[key] = {
            'income': float(row['monthly_income'] or 0),
            'expenses': float(row['monthly_expenses'] or 0)
        }

    monthly_financial_data = []

    for month_offset in range(6):

        month_number = chart_start_month + month_offset
        year_number = chart_start_year

        while month_number > 12:

            month_number -= 12
            year_number += 1

        key = (
            year_number,
            month_number
        )

        month_data = monthly_lookup.get(
            key,
            {'income': 0, 'expenses': 0}
        )

        monthly_financial_data.append(
            {
                'month': calendar.month_abbr[month_number],
                'income': month_data['income'],
                'expenses': month_data['expenses']
            }
        )

    # --------------------------------------------------------
    # RECENT POSTED TRANSACTIONS
    # --------------------------------------------------------

    cursor.execute(
        """
        SELECT
            je.journal_entry_id,
            je.entry_number,
            je.reference_number,
            je.entry_date,
            je.description,
            COALESCE(SUM(jl.debit), 0) AS total_debit,
            COALESCE(SUM(jl.credit), 0) AS total_credit
        FROM journal_entries je
        LEFT JOIN journal_lines jl
            ON je.journal_entry_id = jl.journal_entry_id
        WHERE je.company_id = %s
        AND je.entry_status = 'posted'
        GROUP BY
            je.journal_entry_id,
            je.entry_number,
            je.reference_number,
            je.entry_date,
            je.description
        ORDER BY je.entry_date DESC, je.journal_entry_id DESC
        LIMIT 5
        """,
        (company_id,)
    )

    recent_transactions = cursor.fetchall()

    # --------------------------------------------------------
    # OUTSTANDING TASKS
    # --------------------------------------------------------

    cursor.execute(
        """
        SELECT
            task_id,
            task_title,
            task_description,
            task_priority,
            task_status,
            due_date,
            assigned_to_user_id
        FROM tasks
        WHERE company_id = %s
        AND task_status IN ('pending', 'in_progress')
        ORDER BY due_date IS NULL, due_date ASC, task_id DESC
        LIMIT 5
        """,
        (company_id,)
    )

    dashboard_tasks = cursor.fetchall()

    return {
        'cash_balance': cash_balance,
        'bank_balance': bank_balance,
        'total_income': total_income,
        'total_expenses': total_expenses,
        'net_profit': net_profit,
        'monthly_financial_data': monthly_financial_data,
        'recent_transactions': recent_transactions,
        'dashboard_tasks': dashboard_tasks,
        'financial_year_start': financial_year_start
    }


# ============================================================
# BUSINESS OWNER DASHBOARD
# ============================================================

@app.route('/business-owner/dashboard')
def business_owner_dashboard():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':

        flash(
            'You do not have permission to access this dashboard.',
            'error'
        )

        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        # Retrieve businesses linked to this owner
        cursor.execute("""
            SELECT
                companies.company_id,
                companies.registered_name,
                companies.trading_name,
                companies.registration_number,
                companies.business_type,
                companies.industry,
                companies.financial_year_end_month
            FROM companies
            INNER JOIN company_users
                ON companies.company_id = company_users.company_id
            WHERE company_users.user_id = %s
            AND company_users.membership_status = 'active'
            ORDER BY companies.company_id ASC
            """,
            (session['user_id'],)
        )

        business_accounts = cursor.fetchall()

        if not business_accounts:

            session.pop('active_company_id', None)

            flash(
                'No active business account is linked to your profile.',
                'error'
            )

            return render_template(
                'business_owner_dashboard.html',
                notifications=[],
                unread_count=0,
                business_accounts=[],
                current_company=None,
                company_name='Business name',
                dashboard_data=None
            )

        active_company_id = session.get('active_company_id')
        current_company = None

        if active_company_id:

            for company in business_accounts:

                if company['company_id'] == active_company_id:
                    current_company = company
                    break

        if current_company is None:

            current_company = business_accounts[0]

            session['active_company_id'] = current_company['company_id']

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        dashboard_data = get_business_dashboard_data(
            cursor,
            current_company['company_id'],
            current_company['financial_year_end_month']
        )

    except Error as e:

        print('Business Owner dashboard database error:', e)

        flash(
            'Unable to load your business dashboard. Please try again.',
            'error'
        )

        return redirect(url_for('login'))

    finally:

        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    # Retrieve notifications
    user_notifications, unread_count = get_notifications(session['user_id'])

    return render_template(
        'business_owner_dashboard.html',
        notifications=user_notifications,
        unread_count=unread_count,
        business_accounts=business_accounts,
        current_company=current_company,
        company_name=company_name,
        dashboard_data=dashboard_data
    )


# ============================================================
# SWITCH BUSINESS ACCOUNT
# ============================================================

@app.route('/switch-business-account', methods=['POST'])
def switch_business_account():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':

        flash(
            'You do not have permission to perform this action.',
            'error'
        )

        return redirect(url_for('login'))

    company_id = request.form.get('company_id', type=int)

    if not company_id:

        flash(
            'Please select a valid business account.',
            'error'
        )

        return redirect(url_for('business_owner_dashboard'))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT companies.company_id
            FROM companies
            INNER JOIN company_users
                ON companies.company_id = company_users.company_id
            WHERE companies.company_id = %s
            AND company_users.user_id = %s
            AND company_users.membership_status = 'active'
            LIMIT 1
        """, (company_id, session['user_id']))

        company = cursor.fetchone()

        if not company:

            flash(
                'You do not have access to that business account.',
                'error'
            )

            return redirect(url_for('business_owner_dashboard'))

        session['active_company_id'] = company['company_id']

        flash(
            'Business account switched successfully.',
            'business_switched'
        )

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for('business_owner_dashboard'))


# ============================================================
# ADD BUSINESS ACCOUNT PAGE
# ============================================================

@app.route('/add-business-account')
def add_business_account():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':

        flash(
            'You do not have permission to access this page.',
            'error'
        )

        return redirect(url_for('login'))

    return render_template(
        'add_business_account.html',
        company_name='Business name'
    )


# ============================================================
# SAVE ADDITIONAL BUSINESS
# ============================================================

@app.route('/save-additional-business', methods=['POST'])
def save_additional_business():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':

        flash(
            'You do not have permission to perform this action.',
            'error'
        )

        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:

        trading_name = request.form.get(
            'trading_name', ''
        ).strip()

        registered_name = request.form.get(
            'registered_name', ''
        ).strip()

        registration_number = request.form.get(
            'registration_number', ''
        ).strip() or None

        business_type = request.form.get('business_type', '').strip()
        industry = request.form.get('industry', '').strip()

        business_email = request.form.get(
            'business_email', ''
        ).strip().lower()

        business_phone = request.form.get(
            'business_phone', ''
        ).strip()

        physical_address = request.form.get(
            'physical_address', ''
        ).strip()

        city = request.form.get('city', '').strip()
        province = request.form.get('province', '').strip()

        postal_address = request.form.get(
            'postal_address', ''
        ).strip() or None

        website = request.form.get(
            'website', ''
        ).strip() or None

        income_tax = request.form.get(
            'income_tax', ''
        ).strip() or None

        vat_registered = request.form.get(
            'vat_registered', ''
        ).strip()

        vat_number = request.form.get(
            'vat_number', ''
        ).strip() or None

        paye_number = request.form.get(
            'paye_number', ''
        ).strip() or None

        uif_number = request.form.get(
            'uif_number', ''
        ).strip() or None

        sdl_number = request.form.get(
            'sdl_number', ''
        ).strip() or None

        employees = request.form.get(
            'employees', ''
        ).strip()

        start_date = request.form.get(
            'start_date', ''
        ).strip()

        financial_year = request.form.get(
            'financial_year', ''
        ).strip()

        payroll_required = request.form.get(
            'payroll_required', ''
        ).strip()

        directors, owners, people_error = get_company_people_from_form()

        if people_error:
            flash(people_error, 'error')
            return redirect(url_for('add_business_account'))

        configuration, configuration_error = get_company_configuration_from_form()

        if configuration_error:
            flash(configuration_error, 'error')
            return redirect(url_for('add_business_account'))

        required_fields = [
            trading_name, registered_name, business_type,
            industry, business_email, business_phone,
            physical_address, city, province, vat_registered,
            employees, start_date, financial_year, payroll_required
        ]

        if not all(required_fields):

            flash(
                'Please complete all required business fields.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        email_pattern = r'[^@\s]+@[^@\s]+\.[^@\s]+'

        if not re.fullmatch(email_pattern, business_email):

            flash(
                'Enter a valid business email address.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        if not re.fullmatch(r'\d{10}', business_phone):

            flash(
                'Enter a valid 10-digit business phone number.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        allowed_business_types = {
            'Sole Proprietor', 'Partnership', 'Private Company',
            'Public Company', 'Non-Profit Company',
            'Close Corporation', 'Other'
        }

        if business_type not in allowed_business_types:

            flash(
                'Select a valid business type.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        allowed_industries = {
            'Retail', 'Construction', 'Manufacturing',
            'Technology', 'Agriculture', 'Transport',
            'Hospitality', 'Professional Services', 'Other'
        }

        if industry not in allowed_industries:

            flash(
                'Select a valid industry.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        if vat_registered not in {'Yes', 'No'}:
            flash('Select a valid VAT registration option.', 'error')
            return redirect(url_for('add_business_account'))

        if vat_registered == 'Yes' and not vat_number:

            flash(
                'Enter the VAT number if the business is VAT registered.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        try:

            employees = int(employees)

            if employees < 0:
                raise ValueError

        except ValueError:

            flash(
                'Enter a valid number of employees.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        try:

            business_start_date = datetime.strptime(
                start_date,
                '%Y-%m-%d'
            ).date()

        except ValueError:

            flash(
                'Enter a valid business start date.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        allowed_months = {
            'January',
            'February',
            'March',
            'April',
            'May',
            'June',
            'July',
            'August',
            'September',
            'October',
            'November',
            'December'
        }

        if financial_year not in allowed_months:

            flash(
                'Select a valid financial year-end month.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        if payroll_required not in {'Yes', 'No'}:
            flash('Select a valid payroll option.', 'error')
            return redirect(url_for('add_business_account'))

        connection = get_db_connection()
        cursor = connection.cursor()
        connection.start_transaction()

        if registration_number:

            cursor.execute(
                """
                SELECT company_id
                FROM companies
                WHERE registration_number = %s
                """,
                (registration_number,)
            )

            if cursor.fetchone():

                connection.rollback()

                flash(
                    'This company registration number is already registered.',
                    'error'
                )

                return redirect(url_for('add_business_account'))

        role_id = get_role_id(cursor, 'Business Owner')

        cursor.execute(
            """
            INSERT INTO companies (
                registered_name, trading_name, registration_number,
                business_type, industry, nature_of_business,
                business_email, business_phone, physical_address,
                city, province, postal_address, website,
                income_tax_number, vat_registered, vat_number,
                paye_number, uif_number, sdl_number,
                number_of_employees, created_by_user_id,
                business_start_date, financial_year_end_month,
                payroll_required
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                registered_name, trading_name, registration_number,
                business_type, industry, nature_of_business,
                business_email, business_phone, physical_address,
                city, province, postal_address, website,
                income_tax, vat_registered, vat_number,
                paye_number, uif_number, sdl_number,
                employees, session['user_id'], business_start_date,
                financial_year, payroll_required
            )
        )

        new_company_id = cursor.lastrowid

        save_company_people(
            cursor, new_company_id, directors, owners
        )

        save_company_configuration(
            cursor, new_company_id, configuration
        )

        create_default_chart_of_accounts(
            cursor,
            new_company_id
        )

        cursor.execute(
            """
            INSERT INTO company_users (
                user_id, company_id, membership_status,
                invited_by_user_id
            )
            VALUES (%s, %s, %s, %s)
            """,
            (
                session['user_id'],
                new_company_id,
                'active',
                session['user_id']
            )
        )

        cursor.execute(
            """
            INSERT INTO user_company_roles (
                user_id, company_id, role_id, assigned_by_user_id
            )
            VALUES (%s, %s, %s, %s)
            """,
            (
                session['user_id'],
                new_company_id,
                role_id,
                session['user_id']
            )
        )

        connection.commit()

        session['active_company_id'] = new_company_id

        flash(
            'Your additional business account has been created successfully.',
            'success'
        )

        return redirect(url_for('business_owner_dashboard'))

    except Error as e:

        if connection:
            connection.rollback()

        print('Additional business database error:', e)

        flash(
            'The additional business could not be saved. '
            'Please check your information and try again.',
            'error'
        )

    except Exception as e:

        if connection:
            connection.rollback()

        print('Additional business error:', e)

        flash(
            'An unexpected error occurred while saving the business.',
            'error'
        )

    finally:

        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return redirect(url_for('add_business_account'))



# <Get Active Business Company>

def get_active_business_company(cursor, user_id):

    active_company_id = session.get('active_company_id')

    if active_company_id:

        cursor.execute(
            """
            SELECT
                companies.company_id,
                companies.registered_name,
                companies.trading_name
            FROM companies
            INNER JOIN company_users
                ON companies.company_id = company_users.company_id
            WHERE companies.company_id = %s
            AND company_users.user_id = %s
            AND company_users.membership_status = 'active'
            LIMIT 1
            """,
            (active_company_id, user_id)
        )

        company = cursor.fetchone()

        if company:
            return company

    cursor.execute(
        """
        SELECT
            companies.company_id,
            companies.registered_name,
            companies.trading_name
        FROM companies
        INNER JOIN company_users
            ON companies.company_id = company_users.company_id
        WHERE company_users.user_id = %s
        AND company_users.membership_status = 'active'
        ORDER BY companies.company_id ASC
        LIMIT 1
        """,
        (user_id,)
    )

    company = cursor.fetchone()

    if company:
        session['active_company_id'] = company['company_id']

    return company


# <Chart of Accounts>

@app.route('/business-owner/chart-of-accounts')
def chart_of_accounts():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        search = request.args.get('search', '').strip()
        selected_type = request.args.get('type', '').strip()

        allowed_types = {
            'Asset', 'Liability', 'Equity', 'Income', 'Expense'
        }

        sql = """
            SELECT
                account_id,
                account_code,
                account_name,
                account_type,
                account_subtype,
                description,
                is_system_account,
                account_status
            FROM accounts
            WHERE company_id = %s
        """

        parameters = [company_id]

        if search:
            sql += """
                AND (
                    account_code LIKE %s
                    OR account_name LIKE %s
                )
            """

            parameters.extend([
                f'%{search}%',
                f'%{search}%'
            ])

        if selected_type in allowed_types:
            sql += " AND account_type = %s"
            parameters.append(selected_type)

        sql += " ORDER BY account_code ASC"

        cursor.execute(sql, tuple(parameters))
        accounts = cursor.fetchall()

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        return render_template(
            'chart_of_accounts.html',
            accounts=accounts,
            company_name=company_name,
            search=search,
            selected_type=selected_type
        )

    except Error as e:
        print('Chart of Accounts database error:', e)
        flash('Unable to load the Chart of Accounts.', 'error')
        return redirect(url_for('business_owner_dashboard'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


# <Add Chart of Accounts Entry>

@app.route('/business-owner/chart-of-accounts/add', methods=['GET', 'POST'])
def add_chart_account():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        if request.method == 'POST':

            account_code = request.form.get(
                'account_code', ''
            ).strip()

            account_name = request.form.get(
                'account_name', ''
            ).strip()

            account_type = request.form.get(
                'account_type', ''
            ).strip()

            account_subtype = request.form.get(
                'account_subtype', ''
            ).strip() or None

            description = request.form.get(
                'description', ''
            ).strip() or None

            allowed_types = {
                'Asset', 'Liability', 'Equity', 'Income', 'Expense'
            }

            if not account_code or not account_name or not account_type:
                flash('Complete all required account fields.', 'error')

            elif account_type not in allowed_types:
                flash('Select a valid account type.', 'error')

            else:
                cursor.execute(
                    """
                    SELECT account_id
                    FROM accounts
                    WHERE company_id = %s
                    AND account_code = %s
                    """,
                    (company_id, account_code)
                )

                existing_account = cursor.fetchone()

                if existing_account:
                    flash(
                        'This account code already exists for this business.',
                        'error'
                    )

                else:
                    cursor.execute(
                        """
                        INSERT INTO accounts (
                            company_id,
                            account_code,
                            account_name,
                            account_type,
                            account_subtype,
                            description,
                            is_system_account,
                            account_status
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            company_id,
                            account_code,
                            account_name,
                            account_type,
                            account_subtype,
                            description,
                            0,
                            'active'
                        )
                    )

                    connection.commit()

                    flash('Account added successfully.', 'success')

                    return redirect(url_for('chart_of_accounts'))

        return render_template(
            'add_chart_account.html',
            company_name=company_name
        )

    except Error as e:
        if connection:
            connection.rollback()

        print('Add Chart of Accounts database error:', e)
        flash('Unable to save the account. Please try again.', 'error')

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return redirect(url_for('chart_of_accounts'))


# <Accounting Periods>

def lock_accounting_company(cursor, company_id):
    # Posting and period changes acquire this lock before journal rows.
    cursor.execute(
        """
        SELECT company_id FROM companies WHERE company_id = %s FOR UPDATE
        """,
        (company_id,)
    )
    return cursor.fetchone() is not None


def accounting_period_is_locked(cursor, company_id, entry_date):
    # A locking read sees changes committed while this transaction waited.
    cursor.execute(
        """
        SELECT period_start FROM accounting_period_locks
        WHERE company_id = %s AND period_start = %s
        FOR UPDATE
        """,
        (company_id, entry_date.replace(day=1))
    )
    return cursor.fetchone() is not None


@app.route('/business-owner/accounting-periods', methods=['GET', 'POST'])
def accounting_periods():
    import secrets

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    user_id = session['user_id']
    changing = request.method == 'POST'
    if changing:
        token = request.form.get('csrf_token', '')
        expected = session.get('period_csrf', '')
        if not expected or not secrets.compare_digest(expected.encode(), token.encode()):
            flash('Refresh the Accounting Periods page and try again.', 'error')
            return redirect(url_for('accounting_periods'))

        action = request.form.get('action')
        month = request.form.get('period_month', '')
        try:
            period_start = date.fromisoformat(f'{month}-01')
            if month != period_start.isoformat()[:7] or period_start.year < 1000:
                raise ValueError
        except ValueError:
            flash('Choose a valid accounting month.', 'error')
            return redirect(url_for('accounting_periods'))

        if action not in {'lock', 'reopen'}:
            flash('Choose a valid period action.', 'error')
            return redirect(url_for('accounting_periods'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        if changing:
            connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        company = get_active_business_company(cursor, user_id)
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        company_id = company['company_id']

        if changing and (
            request.form.get('company_id') != str(company_id)
            or not lock_accounting_company(cursor, company_id)
        ):
            flash('The active business changed. Review the month and try again.', 'error')
            return redirect(url_for('accounting_periods'))

        cursor.execute(
            """
            SELECT 1
            FROM user_company_roles AS ucr
            INNER JOIN roles AS r ON r.role_id = ucr.role_id
            INNER JOIN company_users AS cu
                ON cu.company_id = ucr.company_id AND cu.user_id = ucr.user_id
            WHERE ucr.company_id = %s AND ucr.user_id = %s
            AND r.role_name = 'Business Owner' AND cu.membership_status = 'active'
            LIMIT 1
            """ + (' FOR UPDATE' if changing else ''),
            (company_id, user_id)
        )
        if not cursor.fetchone():
            flash('Only a Business Owner for this company can manage its periods.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        if changing:
            locked = accounting_period_is_locked(cursor, company_id, period_start)
            if action == 'lock' and not locked:
                cursor.execute(
                    """
                    INSERT INTO accounting_period_locks
                        (company_id, period_start, locked_by_user_id)
                    VALUES (%s, %s, %s)
                    """,
                    (company_id, period_start, user_id)
                )
            elif action == 'reopen' and locked:
                cursor.execute(
                    """
                    DELETE FROM accounting_period_locks
                    WHERE company_id = %s AND period_start = %s
                    """,
                    (company_id, period_start)
                )
            else:
                state = 'locked' if locked else 'open'
                flash(f'{month} is already {state}.', 'success')
                return redirect(url_for('accounting_periods'))

            state = 'locked' if action == 'lock' else 'reopened'
            cursor.execute(
                """
                INSERT INTO audit_logs (user_id, company_id, action, description)
                VALUES (%s, %s, %s, %s)
                """,
                (user_id, company_id, f'accounting_period_{state}', month)
            )
            connection.commit()
            flash(f'Accounting period {month} {state}.', 'success')
            return redirect(url_for('accounting_periods'))

        cursor.execute(
            """
            SELECT period_start, locked_at
            FROM accounting_period_locks
            WHERE company_id = %s
            ORDER BY period_start DESC
            """,
            (company_id,)
        )
        if 'period_csrf' not in session:
            session['period_csrf'] = secrets.token_urlsafe(32)
        return render_template(
            'accounting_periods.html',
            company=company,
            periods=cursor.fetchall(),
            csrf_token=session['period_csrf'],
            current_month=date.today().strftime('%Y-%m')
        )
    except Error:
        app.logger.exception('Accounting period operation failed')
        flash('Unable to access Accounting Periods. Check that the database update has been applied.', 'error')
        return redirect(url_for('business_owner_dashboard'))
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()


# <Trial Balance>

@app.route('/business-owner/vat201-review', methods=['GET', 'POST'])
def vat201_review():
    return vat_schedules(review=True)


@app.route('/business-owner/vat-schedules')
def vat_schedules(review=False):
    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    from vat_review_drafts import (
        load_drafts, prepare_draft_save, render_saved_draft, save_draft, snapshot_payload
    )

    saving = review and request.method == 'POST'
    if review and not prepare_draft_save(request, session):
        flash('Refresh the VAT worksheet and try again.', 'error')
        return redirect(url_for('vat201_review'))

    today = date.today()
    try:
        start_date = date.fromisoformat(request.args.get('date_from') or today.replace(day=1).isoformat())
        end_date = date.fromisoformat(request.args.get('date_to') or today.isoformat())
        if start_date.year < 1000 or start_date > end_date:
            raise ValueError
    except ValueError:
        flash('Enter a valid VAT schedule date range.', 'error')
        return redirect(url_for('vat201_review' if review else 'vat_schedules'))

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        if saving:
            connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)
        company = get_active_business_company(cursor, session['user_id'])
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']
        if saving and not lock_accounting_company(cursor, company_id):
            flash('Business account not found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        draft_id = request.args.get('draft_id', type=int) if review and not saving else None
        if draft_id is not None:
            return render_saved_draft(cursor, company, draft_id)

        cursor.execute(
            """
            SELECT a.account_code, je.journal_entry_id, je.entry_number, je.entry_date,
                   je.reference_number AS journal_reference, je.description,
                   jl.debit, jl.credit,
                   b.invoice_reference AS bill_reference,
                   cn.credit_reference,
                   cash.payment_journal_id AS vat_payment_journal_id,
                   cash.document_journal_id AS vat_document_journal_id,
                   (SELECT MIN(si.invoice_number) FROM sales_invoices AS si
                    WHERE si.company_id = je.company_id AND si.journal_entry_id = je.journal_entry_id
                      AND si.invoice_status = 'posted') AS invoice_number,
                   (SELECT MIN(ct.transaction_number) FROM customer_transactions AS ct
                    WHERE ct.company_id = je.company_id AND ct.journal_entry_id = je.journal_entry_id
                      AND ct.transaction_type = 'credit_note'
                      AND ct.transaction_status = 'posted') AS customer_credit_number
            FROM journal_entries AS je
            INNER JOIN journal_lines AS jl ON jl.journal_entry_id = je.journal_entry_id
            INNER JOIN accounts AS a
                ON a.company_id = je.company_id AND a.account_id = jl.account_id
            LEFT JOIN supplier_bills AS b
                ON b.company_id = je.company_id AND b.journal_entry_id = je.journal_entry_id
            LEFT JOIN supplier_credit_notes AS cn
                ON cn.company_id = je.company_id AND cn.journal_entry_id = je.journal_entry_id
            LEFT JOIN vat_cash_recognitions AS cash
                ON cash.company_id = je.company_id AND cash.vat_journal_id = je.journal_entry_id
            WHERE je.company_id = %s AND je.entry_status = 'posted'
              AND je.entry_date BETWEEN %s AND %s
              AND a.account_code IN ('1300', '2100')
            ORDER BY je.entry_date, je.journal_entry_id, jl.journal_line_id
            """,
            (company['company_id'], start_date, end_date)
        )
        schedules = build_vat_schedules(cursor.fetchall())
        worksheet = None
        drafts = []
        snapshot_hash = None
        if review:
            cursor.execute(
                """
                SELECT vat_registered, vat_method, effective_date
                FROM company_vat_settings WHERE company_id = %s
                """,
                (company['company_id'],)
            )
            settings = cursor.fetchone()
            worksheet = build_vat201_review(schedules, settings, start_date)
            if settings and settings['vat_method'] == 'payments_basis':
                cursor.execute(
                    """
                    SELECT COUNT(*) AS unallocated
                    FROM customer_transactions AS ct
                    WHERE ct.company_id = %s AND ct.transaction_type = 'receipt'
                      AND ct.transaction_status = 'posted' AND ct.transaction_date BETWEEN %s AND %s
                      AND ct.credit_amount > COALESCE((
                          SELECT SUM(ca.allocated_amount) FROM customer_allocations AS ca
                          WHERE ca.company_id = ct.company_id AND ca.customer_id = ct.customer_id
                            AND ca.payment_transaction_id = ct.customer_transaction_id
                            AND ca.allocation_status = 'active'
                      ), 0)
                    """,
                    (company_id, start_date, end_date)
                )
                unallocated = cursor.fetchone()['unallocated']
                if unallocated:
                    worksheet['warnings'].append(
                        f'{unallocated} customer receipt(s) still have unallocated amounts. Review them before saving.'
                    )
                    worksheet['document_difference'] = None
            if saving and request.form.get('action') == 'finalise':
                from vat_review_finalisation import finalise_vat_review

                draft_id = request.form.get('draft_id', type=int)
                if not draft_id or draft_id < 1:
                    flash('Choose a saved VAT draft to finalise.', 'error')
                    return redirect(url_for('vat201_review'))
                _, current_hash = snapshot_payload(company_id, start_date, end_date, schedules, worksheet)
                return finalise_vat_review(
                    connection, cursor, company_id, session['user_id'], draft_id,
                    start_date, end_date, current_hash, worksheet, schedules, request.form
                )
            if saving:
                return save_draft(
                    connection, cursor, company_id, session['user_id'], start_date, end_date,
                    schedules, worksheet, request.form.get('snapshot_hash', '')
                )
            drafts = load_drafts(cursor, company_id)
            _, snapshot_hash = snapshot_payload(company_id, start_date, end_date, schedules, worksheet)

        return render_template(
            'vat_schedules.html', company=company, schedules=schedules,
            date_from=start_date, date_to=end_date, worksheet=worksheet,
            drafts=drafts, snapshot_hash=snapshot_hash, saved=None
        )
    except Error:
        app.logger.exception('VAT schedules could not be loaded')
        flash('Unable to load VAT schedules.', 'error')
        return redirect(url_for('business_owner_dashboard'))
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if saving and connection.in_transaction:
                connection.rollback()
            connection.close()


def build_vat_schedules(rows):
    zero = Decimal('0.00')
    schedules = {
        '1300': {'title': 'Input VAT', 'documents': [], 'other': [],
                 'document_total': zero, 'other_total': zero},
        '2100': {'title': 'Output VAT', 'documents': [], 'other': [],
                 'document_total': zero, 'other_total': zero},
    }
    for row in rows:
        code = row['account_code']
        schedule = schedules[code]
        debit, credit = row['debit'], row['credit']
        amount = debit - credit if code == '1300' else credit - debit
        if row.get('vat_payment_journal_id'):
            source = 'Supplier payment' if code == '1300' else 'Allocated customer receipt'
            reference = row['journal_reference']
        elif code == '1300' and row['bill_reference']:
            source, reference = 'Supplier bill', row['bill_reference']
        elif code == '1300' and row['credit_reference']:
            source, reference = 'Supplier credit note', row['credit_reference']
        elif code == '2100' and row.get('customer_credit_number'):
            source, reference = 'Customer credit note', row['customer_credit_number']
        elif code == '2100' and row['invoice_number']:
            source, reference = 'Sales invoice', row['invoice_number']
        else:
            source, reference = None, row['journal_reference']
        entry = dict(row, source=source or 'Other ledger entry', reference=reference, amount=amount)
        entry.pop('customer_credit_number', None)
        if not row.get('vat_payment_journal_id'):
            entry.pop('vat_payment_journal_id', None)
            entry.pop('vat_document_journal_id', None)
        if source:
            schedule['documents'].append(entry)
            schedule['document_total'] += amount
        else:
            schedule['other'].append(entry)
            schedule['other_total'] += amount
    return schedules


def build_vat201_review(schedules, settings, start_date):
    input_vat = schedules['1300']['document_total']
    output_vat = schedules['2100']['document_total']
    warnings = []
    if not settings or settings['vat_registered'] != 'Yes' or settings['vat_method'] not in {'invoice_basis', 'payments_basis'}:
        warnings.append('The company needs active VAT settings for this worksheet.')
    elif settings['effective_date'] and start_date < settings['effective_date']:
        warnings.append('The selected range starts before the configured VAT effective date.')

    document_difference = output_vat - input_vat if not warnings else None
    review_count = sum(len(schedule['other']) for schedule in schedules.values())
    if review_count:
        warnings.append(
            f'{review_count} VAT ledger line(s) need review. They are shown below '
            'and have been excluded from the document difference.'
        )
    return {
        'input_vat': input_vat,
        'output_vat': output_vat,
        'document_difference': document_difference,
        'warnings': warnings,
    }


from financial_reporting import financial_totals, fiscal_year_start, posted_account_balances


@app.route('/business-owner/trial-balance')
def trial_balance():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    try:
        supplied_date = request.args.get('as_of')
        as_of = date.fromisoformat(supplied_date) if supplied_date else date.today()
    except ValueError:
        flash('Please enter a valid trial balance date.', 'error')
        return redirect(url_for('trial_balance'))

    show_zero = request.args.get('show_zero') == '1'
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        company = get_active_business_company(cursor, session['user_id'])

        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']
        accounts = posted_account_balances(cursor, company_id, as_of)

        zero = Decimal('0.00')
        rows = []
        total_debit = zero
        total_credit = zero

        for account in accounts:
            net_balance = Decimal(str(account['net_balance']))
            if not show_zero and net_balance == zero:
                continue

            account['debit_balance'] = max(net_balance, zero)
            account['credit_balance'] = max(-net_balance, zero)
            total_debit += account['debit_balance']
            total_credit += account['credit_balance']
            rows.append(account)

        return render_template(
            'trial_balance.html',
            company_name=company['trading_name'] or company['registered_name'],
            as_of=as_of.isoformat(),
            show_zero=show_zero,
            rows=rows,
            total_debit=total_debit,
            total_credit=total_credit,
            difference=total_debit - total_credit
        )

    except Error:
        app.logger.exception('Unable to load the Trial Balance')
        flash('Unable to load the Trial Balance.', 'error')
        return redirect(url_for('business_owner_dashboard'))

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()


@app.route('/business-owner/financial-statements')
def financial_statements():
    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    try:
        as_of = date.fromisoformat(request.args.get('as_of') or date.today().isoformat())
        start_text = request.args.get('date_from')
        date_from = date.fromisoformat(start_text) if start_text else None
        if as_of.year <= 1000 or (date_from and (date_from.year < 1000 or date_from > as_of)):
            raise ValueError
    except ValueError:
        flash('Enter valid report dates with the start on or before the end.', 'error')
        return redirect(url_for('financial_statements'))

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        company = get_active_business_company(cursor, session['user_id'])
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']
        if date_from is None:
            cursor.execute('SELECT financial_year_end_month FROM companies WHERE company_id = %s', (company_id,))
            date_from = fiscal_year_start(as_of, cursor.fetchone()['financial_year_end_month'])
        accounts = posted_account_balances(cursor, company_id, as_of, date_from)
        return render_template(
            'financial_statements.html', company_name=company['trading_name'] or company['registered_name'],
            as_of=as_of.isoformat(), date_from=date_from.isoformat(), **financial_totals(accounts)
        )
    except Error:
        app.logger.exception('Unable to load Financial Statements')
        flash('Unable to load Financial Statements.', 'error')
        return redirect(url_for('business_owner_dashboard'))
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()


# <General Ledger>

@app.route('/business-owner/general-ledger')
def general_ledger():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        # Get the accounts belonging to this business
        cursor.execute(
            """
            SELECT
                account_id,
                account_code,
                account_name,
                account_type
            FROM accounts
            WHERE company_id = %s
            AND account_status = 'active'
            ORDER BY account_code ASC
            """,
            (company_id,)
        )

        accounts = cursor.fetchall()

        selected_account_id = request.args.get('account_id', '').strip()
        date_from = request.args.get('date_from', '').strip()
        date_to = request.args.get('date_to', '').strip()

        # Validate date filters
        try:
            if date_from:
                date.fromisoformat(date_from)

            if date_to:
                date.fromisoformat(date_to)

            if date_from and date_to and date_from > date_to:
                raise ValueError

        except ValueError:
            flash('Please enter a valid date range.', 'error')
            date_from = ''
            date_to = ''

        selected_account = None

        if selected_account_id.isdigit():
            cursor.execute(
                """
                SELECT
                    account_id,
                    account_code,
                    account_name,
                    account_type
                FROM accounts
                WHERE account_id = %s
                AND company_id = %s
                LIMIT 1
                """,
                (int(selected_account_id), company_id)
            )

            selected_account = cursor.fetchone()

            # Historic drill-downs can reference accounts that are now inactive.
            if selected_account and selected_account not in accounts:
                accounts.append(selected_account)

        # Select the first active account if none was selected
        if not selected_account and accounts:
            selected_account = accounts[0]
            selected_account_id = str(selected_account['account_id'])

        transactions = []
        total_debit = Decimal('0.00')
        total_credit = Decimal('0.00')
        opening_balance = Decimal('0.00')
        running_balance = Decimal('0.00')

        if selected_account:

            account_id = selected_account['account_id']
            account_type = selected_account['account_type']

            # Assets and expenses normally have debit balances.
            debit_normal_accounts = {'Asset', 'Expense'}

            if account_type in debit_normal_accounts:
                balance_side = 'Dr'
            else:
                balance_side = 'Cr'

            # Calculate the opening balance before the selected start date
            if date_from:

                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(journal_lines.debit), 0) AS total_debit,
                        COALESCE(SUM(journal_lines.credit), 0) AS total_credit
                    FROM journal_lines
                    INNER JOIN journal_entries
                        ON journal_lines.journal_entry_id =
                           journal_entries.journal_entry_id
                    WHERE journal_lines.account_id = %s
                    AND journal_entries.company_id = %s
                    AND journal_entries.entry_status = 'posted'
                    AND journal_entries.entry_date < %s
                    """,
                    (account_id, company_id, date_from)
                )

                opening_totals = cursor.fetchone()

                if balance_side == 'Dr':
                    opening_balance = (
                        Decimal(str(opening_totals['total_debit']))
                        - Decimal(str(opening_totals['total_credit']))
                    )
                else:
                    opening_balance = (
                        Decimal(str(opening_totals['total_credit']))
                        - Decimal(str(opening_totals['total_debit']))
                    )

            running_balance = opening_balance

            # Retrieve transactions for the selected account
            sql = """
                SELECT
                    journal_entries.journal_entry_id,
                    journal_entries.entry_number,
                    journal_entries.reference_number,
                    journal_entries.entry_date,
                    journal_entries.description AS journal_description,
                    journal_lines.line_description,
                    journal_lines.debit,
                    journal_lines.credit
                FROM journal_lines
                INNER JOIN journal_entries
                    ON journal_lines.journal_entry_id =
                       journal_entries.journal_entry_id
                WHERE journal_lines.account_id = %s
                AND journal_entries.company_id = %s
                AND journal_entries.entry_status = 'posted'
            """

            parameters = [account_id, company_id]

            if date_from:
                sql += " AND journal_entries.entry_date >= %s"
                parameters.append(date_from)

            if date_to:
                sql += " AND journal_entries.entry_date <= %s"
                parameters.append(date_to)

            sql += """
                ORDER BY
                    journal_entries.entry_date ASC,
                    journal_entries.journal_entry_id ASC,
                    journal_lines.journal_line_id ASC
            """

            cursor.execute(sql, tuple(parameters))
            transaction_rows = cursor.fetchall()

            # Calculate totals and running balances
            for transaction in transaction_rows:

                debit = Decimal(str(transaction['debit'] or 0))
                credit = Decimal(str(transaction['credit'] or 0))

                total_debit += debit
                total_credit += credit

                if balance_side == 'Dr':
                    running_balance += debit - credit
                else:
                    running_balance += credit - debit

                transaction['debit'] = debit
                transaction['credit'] = credit
                transaction['running_balance'] = running_balance
                transaction['balance_side'] = balance_side

                transactions.append(transaction)

        return render_template(
            'general_ledger.html',
            company_name=company_name,
            accounts=accounts,
            selected_account=selected_account,
            transactions=transactions,
            date_from=date_from,
            date_to=date_to,
            opening_balance=opening_balance,
            total_debit=total_debit,
            total_credit=total_credit,
            closing_balance=running_balance,
            balance_side=balance_side if selected_account else 'Dr'
        )

    except Error as e:
        print('General Ledger database error:', e)
        flash('Unable to load the General Ledger.', 'error')
        return redirect(url_for('business_owner_dashboard'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


# <Payroll Drafts>

from employee_self_service import register_employee_self_service
from payroll_drafts import register_payroll_drafts

register_payroll_drafts(
    app, get_db_connection, get_active_business_company, lock_accounting_company, accounting_period_is_locked,
)


register_employee_self_service(app, get_db_connection, get_active_business_company, lock_accounting_company)


# <Cashbook and Banking>

@app.route('/business-owner/cashbook')
def cashbook():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        # Get cash and bank ledger accounts for this business
        cursor.execute(
            """
            SELECT
                account_id,
                account_code,
                account_name,
                account_type,
                account_subtype
            FROM accounts
            WHERE company_id = %s
            AND account_type = 'Asset'
            AND account_status = 'active'
            AND (
                account_code IN ('1000', '1010')
                OR LOWER(account_name) LIKE '%cash%'
                OR LOWER(account_name) LIKE '%bank%'
                OR LOWER(COALESCE(account_subtype, '')) IN ('cash', 'bank')
            )
            ORDER BY account_code ASC
            """,
            (company_id,)
        )

        cash_accounts = cursor.fetchall()

        selected_account_id = request.args.get(
            'account_id', ''
        ).strip()

        date_from = request.args.get('date_from', '').strip()
        date_to = request.args.get('date_to', '').strip()

        # Validate the date range
        try:
            if date_from:
                date.fromisoformat(date_from)

            if date_to:
                date.fromisoformat(date_to)

            if date_from and date_to and date_from > date_to:
                raise ValueError

        except ValueError:
            flash('Please enter a valid date range.', 'error')
            date_from = ''
            date_to = ''

        selected_account = None

        if selected_account_id.isdigit():
            cursor.execute(
                """
                SELECT
                    account_id,
                    account_code,
                    account_name,
                    account_type,
                    account_subtype
                FROM accounts
                WHERE account_id = %s
                AND company_id = %s
                AND account_type = 'Asset'
                AND account_status = 'active'
                AND (
                    account_code IN ('1000', '1010')
                    OR LOWER(account_name) LIKE '%cash%'
                    OR LOWER(account_name) LIKE '%bank%'
                    OR LOWER(COALESCE(account_subtype, '')) IN ('cash', 'bank')
                )
                LIMIT 1
                """,
                (int(selected_account_id), company_id)
            )

            selected_account = cursor.fetchone()

        if not selected_account and cash_accounts:
            selected_account = cash_accounts[0]
            selected_account_id = str(selected_account['account_id'])

        transactions = []
        opening_balance = Decimal('0.00')
        total_receipts = Decimal('0.00')
        total_payments = Decimal('0.00')
        closing_balance = Decimal('0.00')

        if selected_account:

            account_id = selected_account['account_id']

            # Calculate the balance before the selected start date
            if date_from:
                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(journal_lines.debit), 0) AS total_debit,
                        COALESCE(SUM(journal_lines.credit), 0) AS total_credit
                    FROM journal_lines
                    INNER JOIN journal_entries
                        ON journal_lines.journal_entry_id =
                           journal_entries.journal_entry_id
                    WHERE journal_lines.account_id = %s
                    AND journal_entries.company_id = %s
                    AND journal_entries.entry_status = 'posted'
                    AND journal_entries.entry_date < %s
                    """,
                    (account_id, company_id, date_from)
                )

                opening_totals = cursor.fetchone()

                opening_balance = (
                    Decimal(str(opening_totals['total_debit']))
                    - Decimal(str(opening_totals['total_credit']))
                )

            closing_balance = opening_balance

            # Retrieve posted cashbook transactions
            sql = """
                SELECT
                    journal_entries.journal_entry_id,
                    journal_entries.entry_number,
                    journal_entries.reference_number,
                    journal_entries.entry_date,
                    journal_entries.description AS journal_description,
                    journal_lines.line_description,
                    journal_lines.debit,
                    journal_lines.credit
                FROM journal_lines
                INNER JOIN journal_entries
                    ON journal_lines.journal_entry_id =
                       journal_entries.journal_entry_id
                WHERE journal_lines.account_id = %s
                AND journal_entries.company_id = %s
                AND journal_entries.entry_status = 'posted'
            """

            parameters = [account_id, company_id]

            if date_from:
                sql += " AND journal_entries.entry_date >= %s"
                parameters.append(date_from)

            if date_to:
                sql += " AND journal_entries.entry_date <= %s"
                parameters.append(date_to)

            sql += """
                ORDER BY
                    journal_entries.entry_date ASC,
                    journal_entries.journal_entry_id ASC,
                    journal_lines.journal_line_id ASC
            """

            cursor.execute(sql, tuple(parameters))
            transaction_rows = cursor.fetchall()

            for transaction in transaction_rows:

                debit = Decimal(str(transaction['debit'] or 0))
                credit = Decimal(str(transaction['credit'] or 0))

                # For an asset account, debit is money received
                # and credit is money paid.
                total_receipts += debit
                total_payments += credit

                closing_balance += debit - credit

                transaction['receipt'] = debit
                transaction['payment'] = credit
                transaction['running_balance'] = closing_balance

                transactions.append(transaction)

        return render_template(
            'cashbook.html',
            company_name=company_name,
            cash_accounts=cash_accounts,
            selected_account=selected_account,
            transactions=transactions,
            date_from=date_from,
            date_to=date_to,
            opening_balance=opening_balance,
            total_receipts=total_receipts,
            total_payments=total_payments,
            closing_balance=closing_balance
        )

    except Error as e:
        print('Cashbook database error:', e)
        flash('Unable to load the Cashbook.', 'error')
        return redirect(url_for('business_owner_dashboard'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


@app.route('/business-owner/bank-reconciliation/link-accounts', methods=['GET', 'POST'])
def link_bank_ledger_accounts():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        if request.method == 'POST':

            bank_account_id = request.form.get(
                'bank_account_id', type=int
            )

            ledger_account_id = request.form.get(
                'ledger_account_id', type=int
            )

            if not bank_account_id or not ledger_account_id:
                flash('Please select both accounts.', 'error')
                return redirect(url_for('link_bank_ledger_accounts'))

            cursor.execute(
                """
                SELECT bank_account_id
                FROM company_bank_accounts
                WHERE bank_account_id = %s
                AND company_id = %s
                AND account_status = 'active'
                """,
                (bank_account_id, company_id)
            )

            bank_account = cursor.fetchone()

            cursor.execute(
                """
                SELECT account_id
                FROM accounts
                WHERE account_id = %s
                AND company_id = %s
                AND account_type = 'Asset'
                AND account_status = 'active'
                AND (
                    account_code = '1010'
                    OR LOWER(account_name) LIKE '%bank%'
                )
                """,
                (ledger_account_id, company_id)
            )

            ledger_account = cursor.fetchone()

            if not bank_account or not ledger_account:
                flash('Invalid bank account or ledger account.', 'error')
                return redirect(url_for('link_bank_ledger_accounts'))

            cursor.execute(
                """
                UPDATE company_bank_accounts
                SET ledger_account_id = %s
                WHERE bank_account_id = %s
                AND company_id = %s
                """,
                (ledger_account_id, bank_account_id, company_id)
            )

            connection.commit()

            flash('Bank account linked successfully.', 'success')

            return redirect(url_for('link_bank_ledger_accounts'))

        cursor.execute(
            """
            SELECT
                bank_account_id,
                bank_name,
                account_holder,
                account_number,
                account_type,
                ledger_account_id
            FROM company_bank_accounts
            WHERE company_id = %s
            AND account_status = 'active'
            ORDER BY bank_name
            """,
            (company_id,)
        )

        bank_accounts = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                account_id,
                account_code,
                account_name
            FROM accounts
            WHERE company_id = %s
            AND account_type = 'Asset'
            AND account_status = 'active'
            AND (
                account_code = '1010'
                OR LOWER(account_name) LIKE '%bank%'
            )
            ORDER BY account_code
            """,
            (company_id,)
        )

        ledger_accounts = cursor.fetchall()

        return render_template(
            'link_bank_ledger_accounts.html',
            bank_accounts=bank_accounts,
            ledger_accounts=ledger_accounts
        )

    except Error as e:

        if connection:
            connection.rollback()

        print('Bank account linking error:', e)

        flash('Unable to load bank account information.', 'error')

        return redirect(url_for('business_owner_dashboard'))

    finally:

        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


@app.route('/business-owner/bank-reconciliation', methods=['GET', 'POST'])
def bank_reconciliation():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        if request.method == 'POST':

            bank_account_id = request.form.get(
                'bank_account_id', type=int
            )

            start_date = request.form.get('statement_start_date')
            end_date = request.form.get('statement_end_date')

            opening_balance = request.form.get(
                'statement_opening_balance', ''
            ).strip()

            closing_balance = request.form.get(
                'statement_closing_balance', ''
            ).strip()

            if not all([
                bank_account_id,
                start_date,
                end_date,
                opening_balance,
                closing_balance
            ]):
                flash('Please complete all reconciliation details.', 'error')
                return redirect(url_for('bank_reconciliation'))

            try:
                start_date = date.fromisoformat(start_date)
                end_date = date.fromisoformat(end_date)

                opening_balance = Decimal(opening_balance)
                closing_balance = Decimal(closing_balance)

            except (ValueError, InvalidOperation):
                flash('Please enter valid dates and balances.', 'error')
                return redirect(url_for('bank_reconciliation'))

            if start_date > end_date:
                flash('The statement start date cannot be after the end date.', 'error')
                return redirect(url_for('bank_reconciliation'))

            cursor.execute(
                """
                SELECT
                    bank_account_id,
                    ledger_account_id
                FROM company_bank_accounts
                WHERE bank_account_id = %s
                AND company_id = %s
                AND account_status = 'active'
                AND ledger_account_id IS NOT NULL
                """,
                (bank_account_id, company_id)
            )

            bank_account = cursor.fetchone()

            if not bank_account:
                flash(
                    'Please select an active bank account linked to a ledger account.',
                    'error'
                )
                return redirect(url_for('bank_reconciliation'))

            ledger_account_id = bank_account['ledger_account_id']

            cursor.execute(
                """
                SELECT COALESCE(SUM(jl.debit - jl.credit), 0)
                    AS ledger_opening_balance
                FROM journal_lines jl
                INNER JOIN journal_entries je
                    ON je.journal_entry_id = jl.journal_entry_id
                WHERE je.company_id = %s
                AND jl.account_id = %s
                AND je.entry_status = 'posted'
                AND je.entry_date < %s
                """,
                (company_id, ledger_account_id, start_date)
            )

            opening_result = cursor.fetchone()

            ledger_opening_balance = (
                opening_result['ledger_opening_balance']
            )

            cursor.execute(
                """
                SELECT COALESCE(SUM(jl.debit - jl.credit), 0)
                    AS ledger_closing_balance
                FROM journal_lines jl
                INNER JOIN journal_entries je
                    ON je.journal_entry_id = jl.journal_entry_id
                WHERE je.company_id = %s
                AND jl.account_id = %s
                AND je.entry_status = 'posted'
                AND je.entry_date <= %s
                """,
                (company_id, ledger_account_id, end_date)
            )

            closing_result = cursor.fetchone()

            ledger_closing_balance = (
                closing_result['ledger_closing_balance']
            )

            cursor.execute(
                """
                INSERT INTO bank_reconciliations (
                    company_id,
                    bank_account_id,
                    ledger_account_id,
                    statement_start_date,
                    statement_end_date,
                    statement_opening_balance,
                    statement_closing_balance,
                    ledger_opening_balance,
                    ledger_closing_balance,
                    reconciliation_status,
                    created_by_user_id
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, 'draft', %s
                )
                """,
                (
                    company_id,
                    bank_account_id,
                    ledger_account_id,
                    start_date,
                    end_date,
                    opening_balance,
                    closing_balance,
                    ledger_opening_balance,
                    ledger_closing_balance,
                    session['user_id']
                )
            )

            connection.commit()

            flash('Reconciliation created successfully.', 'success')

            return redirect(url_for('bank_reconciliation'))

        cursor.execute(
            """
            SELECT
                bank_account_id,
                bank_name,
                account_holder,
                account_number,
                account_type
            FROM company_bank_accounts
            WHERE company_id = %s
            AND account_status = 'active'
            AND ledger_account_id IS NOT NULL
            ORDER BY bank_name
            """,
            (company_id,)
        )

        bank_accounts = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                br.reconciliation_id,
                br.statement_start_date,
                br.statement_end_date,
                br.statement_opening_balance,
                br.statement_closing_balance,
                br.ledger_opening_balance,
                br.ledger_closing_balance,
                br.reconciliation_status,
                cba.bank_name,
                cba.account_number
            FROM bank_reconciliations br
            INNER JOIN company_bank_accounts cba
                ON cba.bank_account_id = br.bank_account_id
            WHERE br.company_id = %s
            ORDER BY br.statement_end_date DESC,
                     br.reconciliation_id DESC
            """,
            (company_id,)
        )

        reconciliations = cursor.fetchall()

        return render_template(
            'bank_reconciliation.html',
            bank_accounts=bank_accounts,
            reconciliations=reconciliations
        )

    except Error as e:

        if connection:
            connection.rollback()

        print('Bank reconciliation error:', e)

        flash('Unable to process the bank reconciliation.', 'error')

        return redirect(url_for('business_owner_dashboard'))

    finally:

        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()



@app.route('/business-owner/bank-reconciliation/<int:reconciliation_id>')
def view_bank_reconciliation(reconciliation_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        cursor.execute(
            """
            SELECT
                br.*,
                cba.bank_name,
                cba.account_holder,
                cba.account_number,
                cba.account_type,
                a.account_code,
                a.account_name
            FROM bank_reconciliations br
            INNER JOIN company_bank_accounts cba
                ON cba.bank_account_id = br.bank_account_id
                AND cba.company_id = br.company_id
            INNER JOIN accounts a
                ON a.account_id = br.ledger_account_id
                AND a.company_id = br.company_id
            WHERE br.reconciliation_id = %s
            AND br.company_id = %s
            """,
            (reconciliation_id, company_id)
        )

        reconciliation = cursor.fetchone()

        if not reconciliation:
            flash('Reconciliation record not found.', 'error')
            return redirect(url_for('bank_reconciliation'))

        cursor.execute(
            """
            SELECT
                statement_transaction_id,
                transaction_date,
                description,
                reference_number,
                deposit,
                withdrawal,
                match_status,
                matched_journal_line_id
            FROM bank_statement_transactions
            WHERE reconciliation_id = %s
            ORDER BY transaction_date, statement_transaction_id
            """,
            (reconciliation_id,)
        )

        transactions = cursor.fetchall()

        matching_candidates = {}
        categorisation_accounts = []
        suggestions = {}

        if (reconciliation['reconciliation_status'] == 'draft'
                and any(row['match_status'] == 'unmatched' for row in transactions)):
            cursor.execute(
                """
                SELECT account_id, account_code, account_name
                FROM accounts
                WHERE company_id = %s AND account_id <> %s AND account_status = 'active'
                  AND account_type IN ('Income', 'Expense', 'Equity')
                ORDER BY account_code
                """,
                (company_id, reconciliation['ledger_account_id'])
            )
            categorisation_accounts = cursor.fetchall()
            accounts_by_name = {
                account['account_name'].casefold(): account['account_id']
                for account in categorisation_accounts
            }
            for row in transactions:
                description = row['description'].casefold()
                if row['withdrawal'] > 0 and any(
                    term in description for term in ('bank fee', 'bank charge', 'service fee')
                ):
                    suggestion = accounts_by_name.get('bank charges')
                elif row['deposit'] > 0 and 'capital contribution' in description:
                    suggestion = accounts_by_name.get("owner's capital")
                else:
                    continue
                if suggestion:
                    suggestions[row['statement_transaction_id']] = suggestion

        if reconciliation['reconciliation_status'] == 'draft':

            cursor.execute(
                """
                SELECT
                    jl.journal_line_id,
                    jl.journal_entry_id,
                    jl.line_description,
                    jl.debit,
                    jl.credit,
                    je.entry_number,
                    je.reference_number,
                    je.entry_date,
                    je.description AS journal_description

                FROM journal_lines jl

                INNER JOIN journal_entries je
                    ON je.journal_entry_id = jl.journal_entry_id
                    AND je.company_id = %s

                WHERE jl.account_id = %s
                AND je.entry_status = 'posted'
                AND je.entry_date BETWEEN %s AND %s

                AND NOT EXISTS (
                    SELECT 1
                    FROM bank_statement_transactions bst
                    WHERE bst.matched_journal_line_id =
                          jl.journal_line_id
                )

                ORDER BY je.entry_date, jl.journal_line_id
                """,
                (
                    company_id,
                    reconciliation['ledger_account_id'],
                    reconciliation['statement_start_date'],
                    reconciliation['statement_end_date']
                )
            )

            available_lines = cursor.fetchall()

            for transaction in transactions:

                candidates = []

                deposit = Decimal(str(transaction['deposit']))
                withdrawal = Decimal(str(transaction['withdrawal']))

                if transaction['match_status'] == 'unmatched':

                    for line in available_lines:

                        debit = Decimal(str(line['debit']))
                        credit = Decimal(str(line['credit']))

                        if deposit > 0:
                            if debit == deposit and credit == 0:
                                candidates.append(line)

                        elif withdrawal > 0:
                            if credit == withdrawal and debit == 0:
                                candidates.append(line)

                matching_candidates[
                    transaction['statement_transaction_id']
                ] = candidates

        if reconciliation['reconciliation_status'] == 'draft' and 'bank_csv_csrf' not in session:
            from secrets import token_urlsafe
            session['bank_csv_csrf'] = token_urlsafe(32)

        return render_template(
            'view_bank_reconciliation.html',
            reconciliation=reconciliation,
            transactions=transactions,
            matching_candidates=matching_candidates,
            categorisation_accounts=categorisation_accounts,
            suggestions=suggestions
        )

    except Error as e:
        print('View reconciliation error:', e)
        flash('Unable to open the reconciliation.', 'error')
        return redirect(url_for('bank_reconciliation'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


@app.route('/business-owner/bank-reconciliation/<int:reconciliation_id>/transactions/<int:transaction_id>/post',methods=['POST']
)
def post_bank_statement_transaction(reconciliation_id, transaction_id):
    from secrets import compare_digest

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    detail_url = url_for('view_bank_reconciliation', reconciliation_id=reconciliation_id)
    expected = session.get('bank_csv_csrf', '')
    token = request.form.get('csrf_token', '')
    if not expected or not compare_digest(expected.encode(), token.encode()):
        flash('Refresh the reconciliation page and try again.', 'error')
        return redirect(detail_url)

    account_id = request.form.get('offset_account_id', type=int)
    if not account_id or account_id < 1:
        flash('Select a ledger account to categorise this transaction.', 'error')
        return redirect(detail_url)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)
        user_id = session['user_id']
        company = get_active_business_company(cursor, user_id)
        if not company or not lock_accounting_company(cursor, company['company_id']):
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        company_id = company['company_id']

        cursor.execute(
            """
            SELECT ledger_account_id, reconciliation_status,
                   statement_start_date, statement_end_date
            FROM bank_reconciliations
            WHERE reconciliation_id = %s AND company_id = %s
            FOR UPDATE
            """,
            (reconciliation_id, company_id)
        )
        reconciliation = cursor.fetchone()
        if not reconciliation or reconciliation['reconciliation_status'] != 'draft':
            flash('Only draft reconciliations can post statement transactions.', 'error')
            return redirect(detail_url)

        cursor.execute(
            """
            SELECT transaction_date, description, reference_number,
                   deposit, withdrawal, match_status, matched_journal_line_id
            FROM bank_statement_transactions
            WHERE statement_transaction_id = %s AND reconciliation_id = %s
            FOR UPDATE
            """,
            (transaction_id, reconciliation_id)
        )
        transaction = cursor.fetchone()
        if (not transaction or transaction['match_status'] != 'unmatched'
                or transaction['matched_journal_line_id'] is not None):
            flash('Only unmatched statement lines can be posted.', 'error')
            return redirect(detail_url)

        entry_date = transaction['transaction_date']
        start_date = reconciliation['statement_start_date']
        end_date = reconciliation['statement_end_date']
        if not start_date <= entry_date <= end_date:
            flash('The transaction date falls outside the statement period.', 'error')
            return redirect(detail_url)
        if accounting_period_is_locked(cursor, company_id, entry_date):
            flash('This accounting period is locked. The statement line remains unmatched.', 'error')
            return redirect(detail_url)

        bank_id = reconciliation['ledger_account_id']
        deposit, withdrawal = transaction['deposit'], transaction['withdrawal']
        if not ((deposit > 0 and withdrawal == 0) or (withdrawal > 0 and deposit == 0)):
            flash('The statement line needs either a deposit or a withdrawal.', 'error')
            return redirect(detail_url)

        cursor.execute(
            """
            SELECT account_id, account_type FROM accounts
            WHERE company_id = %s AND account_status = 'active'
              AND account_id IN (%s, %s)
            FOR UPDATE
            """,
            (company_id, bank_id, account_id)
        )
        accounts = {row['account_id']: row['account_type'] for row in cursor.fetchall()}
        if (bank_id not in accounts or account_id == bank_id
                or accounts.get(account_id) not in {'Income', 'Expense', 'Equity'}):
            flash('Choose an active income, expense or equity account for this company.', 'error')
            return redirect(detail_url)

        cursor.execute(
            """
            SELECT jl.journal_line_id
            FROM journal_lines AS jl
            INNER JOIN journal_entries AS je ON je.journal_entry_id = jl.journal_entry_id
            WHERE je.company_id = %s AND je.entry_status = 'posted'
              AND je.entry_date BETWEEN %s AND %s
              AND jl.account_id = %s AND jl.debit = %s AND jl.credit = %s
              AND NOT EXISTS (
                  SELECT 1 FROM bank_statement_transactions AS bst
                  WHERE bst.matched_journal_line_id = jl.journal_line_id
              )
            LIMIT 1
            """,
            (company_id, start_date, end_date, bank_id, deposit, withdrawal)
        )
        if cursor.fetchone():
            flash('A possible posted match exists. Review it before creating another entry.', 'error')
            return redirect(detail_url)

        cursor.execute(
            """
            SELECT 1
            FROM bank_statement_transactions AS bst
            INNER JOIN bank_reconciliations AS br
                ON br.reconciliation_id = bst.reconciliation_id
            WHERE br.company_id = %s AND br.ledger_account_id = %s
              AND bst.reconciliation_id <> %s
              AND bst.match_status = 'matched'
              AND bst.transaction_date = %s AND bst.description = %s
              AND bst.reference_number <=> %s
              AND bst.deposit = %s AND bst.withdrawal = %s
            LIMIT 1
            """,
            (company_id, bank_id, reconciliation_id, entry_date, transaction['description'],
             transaction['reference_number'], deposit, withdrawal)
        )
        if cursor.fetchone():
            flash('An identical statement line is already matched in another reconciliation.', 'error')
            return redirect(detail_url)

        prefix = f'JRN-{entry_date.year}-'
        cursor.execute(
            """
            SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
                   + 1 AS next_number
            FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
            """,
            (company_id, f'{prefix}%')
        )
        next_number = int(cursor.fetchone()['next_number'])
        entry_number = f"{prefix}{next_number:06d}"
        description = transaction['description']
        cursor.execute(
            """
            INSERT INTO journal_entries (
                company_id, entry_number, reference_number, entry_date,
                description, entry_status, created_by_user_id
            )
            VALUES (%s, %s, %s, %s, %s, 'posted', %s)
            """,
            (company_id, entry_number, transaction['reference_number'], entry_date,
             description, user_id)
        )
        journal_id = cursor.lastrowid
        line_sql = """
            INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
            VALUES (%s, %s, %s, %s, %s)
        """
        cursor.execute(line_sql, (journal_id, bank_id, description, deposit, withdrawal))
        bank_line_id = cursor.lastrowid
        cursor.execute(line_sql, (journal_id, account_id, description, withdrawal, deposit))
        cursor.execute(
            """
            UPDATE bank_statement_transactions
            SET match_status = 'matched', matched_journal_line_id = %s
            WHERE statement_transaction_id = %s AND reconciliation_id = %s
            """,
            (bank_line_id, transaction_id, reconciliation_id)
        )
        cursor.execute(
            """
            INSERT INTO audit_logs (user_id, company_id, action, description)
            VALUES (%s, %s, %s, %s)
            """,
            (user_id, company_id, 'bank_statement_transaction_posted',
             f'Statement transaction {transaction_id} posted as {entry_number}.')
        )
        connection.commit()
        flash(f'Journal {entry_number} posted and matched.', 'success')
    except Error:
        app.logger.exception('Bank statement posting failed')
        flash('Unable to post the bank statement transaction.', 'error')
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()

    return redirect(detail_url)


@app.route('/business-owner/bank-reconciliation/<int:reconciliation_id>/complete', methods=['POST'])
def complete_bank_reconciliation(reconciliation_id):
    from secrets import compare_digest

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    detail_url = url_for('view_bank_reconciliation', reconciliation_id=reconciliation_id)
    expected = session.get('bank_csv_csrf', '')
    token = request.form.get('csrf_token', '')
    if not expected or not compare_digest(expected.encode(), token.encode()):
        flash('Refresh the reconciliation page and try again.', 'error')
        return redirect(detail_url)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)
        user_id = session['user_id']
        company = get_active_business_company(cursor, user_id)
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']
        if not lock_accounting_company(cursor, company_id):
            flash('Business account not found.', 'error')
            return redirect(url_for('bank_reconciliation'))

        cursor.execute(
            """
            SELECT ledger_account_id, statement_start_date, statement_end_date,
                   statement_opening_balance, statement_closing_balance,
                   reconciliation_status
            FROM bank_reconciliations
            WHERE reconciliation_id = %s AND company_id = %s
            FOR UPDATE
            """,
            (reconciliation_id, company_id)
        )
        reconciliation = cursor.fetchone()
        if not reconciliation:
            flash('Reconciliation record not found.', 'error')
            return redirect(url_for('bank_reconciliation'))
        if reconciliation['reconciliation_status'] != 'draft':
            flash('Only a draft reconciliation can be completed.', 'error')
            return redirect(detail_url)

        start_date = reconciliation['statement_start_date']
        end_date = reconciliation['statement_end_date']
        account_id = reconciliation['ledger_account_id']

        cursor.execute(
            """
            SELECT
                COALESCE(SUM(bst.deposit - bst.withdrawal), 0) AS movement,
                COALESCE(SUM(CASE
                    WHEN bst.match_status = 'matched'
                     AND bst.transaction_date BETWEEN %s AND %s
                     AND je.company_id = %s
                     AND je.entry_status = 'posted'
                     AND je.entry_date BETWEEN %s AND %s
                     AND jl.account_id = %s
                     AND jl.debit = bst.deposit
                     AND jl.credit = bst.withdrawal
                    THEN 0 ELSE 1 END), 0) AS unresolved
            FROM bank_statement_transactions AS bst
            LEFT JOIN journal_lines AS jl
                ON jl.journal_line_id = bst.matched_journal_line_id
            LEFT JOIN journal_entries AS je
                ON je.journal_entry_id = jl.journal_entry_id
            WHERE bst.reconciliation_id = %s
            """,
            (start_date, end_date, company_id, start_date, end_date, account_id, reconciliation_id)
        )
        totals = cursor.fetchone()
        expected_closing = reconciliation['statement_opening_balance'] + totals['movement']
        if expected_closing != reconciliation['statement_closing_balance']:
            flash(
                f'Statement opening balance plus its transactions gives R {expected_closing:,.2f}. '
                'Check it against the entered statement closing balance.',
                'error'
            )
            return redirect(detail_url)
        if totals['unresolved']:
            flash('Match all statement transactions to valid posted Bank entries before completing.', 'error')
            return redirect(detail_url)

        cursor.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN je.entry_date < %s
                                  THEN jl.debit - jl.credit ELSE 0 END), 0) AS opening,
                COALESCE(SUM(jl.debit - jl.credit), 0) AS closing
            FROM journal_lines AS jl
            INNER JOIN journal_entries AS je ON je.journal_entry_id = jl.journal_entry_id
            WHERE je.company_id = %s AND jl.account_id = %s
              AND je.entry_status = 'posted' AND je.entry_date <= %s
            """,
            (start_date, company_id, account_id, end_date)
        )
        ledger = cursor.fetchone()
        cursor.execute(
            """
            UPDATE bank_reconciliations
            SET reconciliation_status = 'completed', completed_at = CURRENT_TIMESTAMP,
                ledger_opening_balance = %s, ledger_closing_balance = %s
            WHERE reconciliation_id = %s AND company_id = %s
            """,
            (ledger['opening'], ledger['closing'], reconciliation_id, company_id)
        )
        cursor.execute(
            """
            INSERT INTO audit_logs (user_id, company_id, action, description)
            VALUES (%s, %s, %s, %s)
            """,
            (user_id, company_id, 'bank_reconciliation_completed', str(reconciliation_id))
        )
        connection.commit()
        flash('Bank reconciliation completed.', 'success')
    except Error:
        app.logger.exception('Bank reconciliation completion failed')
        flash('Unable to complete the bank reconciliation.', 'error')
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()

    return redirect(detail_url)


@app.route('/business-owner/bank-reconciliation/<int:reconciliation_id>/import-csv', methods=['POST'])
def import_bank_statement_csv(reconciliation_id):
    from secrets import compare_digest
    from bank_statement_csv import MAX_CSV_BYTES, new_statement_rows
    from bank_statement_formats import parse_statement_file

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    reconciliation_url = url_for('view_bank_reconciliation', reconciliation_id=reconciliation_id)
    expected = session.get('bank_csv_csrf', '')
    token = request.form.get('csrf_token', '')
    if not expected or not compare_digest(expected.encode(), token.encode()):
        flash('Refresh the reconciliation page and try again.', 'error')
        return redirect(reconciliation_url)

    upload = request.files.get('statement_csv')
    extension = os.path.splitext(upload.filename or '')[1].lower().lstrip('.') if upload else ''
    if extension not in {'csv', 'ofx', 'pdf'}:
        flash('Choose a CSV, OFX or PDF bank statement file.', 'error')
        return redirect(reconciliation_url)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        company = get_active_business_company(cursor, session['user_id'])
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        cursor.execute(
            """
            SELECT statement_start_date, statement_end_date, reconciliation_status
            FROM bank_reconciliations
            WHERE reconciliation_id = %s AND company_id = %s
            FOR UPDATE
            """,
            (reconciliation_id, company['company_id'])
        )
        reconciliation = cursor.fetchone()
        if not reconciliation or reconciliation['reconciliation_status'] != 'draft':
            flash('Choose a draft reconciliation for your company.', 'error')
            return redirect(url_for('bank_reconciliation'))

        rows = parse_statement_file(
            upload.stream.read(MAX_CSV_BYTES + 1),
            extension,
            reconciliation['statement_start_date'],
            reconciliation['statement_end_date']
        )
        cursor.execute(
            """
            SELECT transaction_date, description, reference_number, deposit, withdrawal
            FROM bank_statement_transactions
            WHERE reconciliation_id = %s
            FOR UPDATE
            """,
            (reconciliation_id,)
        )
        existing = [
            (row['transaction_date'], row['description'].strip(),
             (row['reference_number'] or '').strip() or None,
             row['deposit'], row['withdrawal'])
            for row in cursor.fetchall()
        ]
        new_rows = new_statement_rows(rows, existing)
        if new_rows:
            cursor.executemany(
                """
                INSERT INTO bank_statement_transactions (
                    reconciliation_id, transaction_date, description,
                    reference_number, deposit, withdrawal
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                [(reconciliation_id, *row) for row in new_rows]
            )
        connection.commit()
        flash(
            f'Imported {len(new_rows)} statement line(s). '
            f'Skipped {len(rows) - len(new_rows)} already present.',
            'success'
        )

    except ValueError as error:
        flash(str(error), 'error')
    except Error:
        app.logger.exception('Bank statement import failed')
        flash('Unable to import the bank statement.', 'error')
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()

    return redirect(reconciliation_url)


@app.route('/business-owner/bank-reconciliation/<int:reconciliation_id>/add-transaction',methods=['POST'])
def add_bank_statement_transaction(reconciliation_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to perform this action.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        cursor.execute(
            """
            SELECT
                reconciliation_id,
                statement_start_date,
                statement_end_date,
                reconciliation_status
            FROM bank_reconciliations
            WHERE reconciliation_id = %s
            AND company_id = %s
            FOR UPDATE
            """,
            (reconciliation_id, company_id)
        )

        reconciliation = cursor.fetchone()

        if not reconciliation:
            flash('Reconciliation record not found.', 'error')
            return redirect(url_for('bank_reconciliation'))

        if reconciliation['reconciliation_status'] != 'draft':
            flash('Transactions can only be added to draft reconciliations.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        transaction_date = date.fromisoformat(
            request.form.get('transaction_date', '')
        )

        description = request.form.get('description', '').strip()
        reference_number = request.form.get('reference_number', '').strip()

        deposit = Decimal(request.form.get('deposit') or '0')
        withdrawal = Decimal(request.form.get('withdrawal') or '0')

        if not description:
            flash('Please enter a transaction description.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        if not deposit.is_finite() or not withdrawal.is_finite():
            flash('Please enter valid transaction amounts.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        if deposit < 0 or withdrawal < 0:
            flash('Transaction amounts cannot be negative.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        if (deposit > 0 and withdrawal > 0) or (deposit == 0 and withdrawal == 0):
            flash('Enter either a deposit or a withdrawal, not both.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        if not (
            reconciliation['statement_start_date']
            <= transaction_date
            <= reconciliation['statement_end_date']
        ):
            flash('Transaction date must fall within the statement period.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        cursor.execute(
            """
            INSERT INTO bank_statement_transactions (
                reconciliation_id,
                transaction_date,
                description,
                reference_number,
                deposit,
                withdrawal
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                reconciliation_id,
                transaction_date,
                description,
                reference_number or None,
                deposit,
                withdrawal
            )
        )

        connection.commit()

        flash('Bank statement transaction added successfully.', 'success')

    except (ValueError, InvalidOperation):
        if connection:
            connection.rollback()

        flash('Please enter a valid transaction date and amounts.', 'error')

    except Error as e:
        if connection:
            connection.rollback()

        print('Add bank statement transaction error:', e)
        flash('Unable to add the bank statement transaction.', 'error')

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return redirect(
        url_for(
            'view_bank_reconciliation',
            reconciliation_id=reconciliation_id
        )
    )


@app.route('/business-owner/bank-reconciliation/<int:reconciliation_id>/match/<int:statement_transaction_id>',methods=['POST']
)
def match_bank_statement_transaction(
    reconciliation_id,
    statement_transaction_id
):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to perform this action.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        connection.start_transaction()

        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            connection.rollback()
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        journal_line_id = request.form.get('journal_line_id')

        if not journal_line_id or not journal_line_id.isdigit():
            connection.rollback()
            flash('Please select an accounting transaction.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        journal_line_id = int(journal_line_id)

        cursor.execute(
            """
            SELECT
                bst.statement_transaction_id,
                bst.transaction_date,
                bst.deposit,
                bst.withdrawal,
                bst.match_status,
                br.reconciliation_status,
                br.statement_start_date,
                br.statement_end_date,
                br.ledger_account_id

            FROM bank_statement_transactions bst

            INNER JOIN bank_reconciliations br
                ON br.reconciliation_id = bst.reconciliation_id
                AND br.company_id = %s

            WHERE bst.statement_transaction_id = %s
            AND bst.reconciliation_id = %s

            FOR UPDATE
            """,
            (
                company_id,
                statement_transaction_id,
                reconciliation_id
            )
        )

        statement_transaction = cursor.fetchone()

        if not statement_transaction:
            connection.rollback()
            flash('Bank statement transaction not found.', 'error')
            return redirect(url_for('bank_reconciliation'))

        if statement_transaction['reconciliation_status'] != 'draft':
            connection.rollback()
            flash('Only draft reconciliations can be matched.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        if statement_transaction['match_status'] != 'unmatched':
            connection.rollback()
            flash('This statement transaction has already been processed.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )


        cursor.execute(
            """
            SELECT
                jl.journal_line_id,
                jl.account_id,
                jl.debit,
                jl.credit,
                je.entry_status,
                je.entry_date

            FROM journal_lines jl

            INNER JOIN journal_entries je
                ON je.journal_entry_id = jl.journal_entry_id
                AND je.company_id = %s

            WHERE jl.journal_line_id = %s
            FOR UPDATE
            """,
            (company_id, journal_line_id)
        )

        journal_line = cursor.fetchone()

        if not journal_line:
            connection.rollback()
            flash('Accounting transaction not found.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        if journal_line['entry_status'] != 'posted':
            connection.rollback()
            flash('Only posted accounting transactions can be matched.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        if journal_line['account_id'] != statement_transaction['ledger_account_id']:
            connection.rollback()
            flash('The selected transaction belongs to another ledger account.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        if not (
            statement_transaction['statement_start_date']
            <= journal_line['entry_date']
            <= statement_transaction['statement_end_date']
        ):
            connection.rollback()
            flash('The accounting transaction is outside the statement period.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        cursor.execute(
            """
            SELECT statement_transaction_id
            FROM bank_statement_transactions
            WHERE matched_journal_line_id = %s
            FOR UPDATE
            """,
            (journal_line_id,)
        )

        existing_match = cursor.fetchone()

        if existing_match:
            connection.rollback()
            flash('This accounting transaction has already been matched.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        deposit = Decimal(str(statement_transaction['deposit']))
        withdrawal = Decimal(str(statement_transaction['withdrawal']))

        debit = Decimal(str(journal_line['debit']))
        credit = Decimal(str(journal_line['credit']))

        if deposit > 0:
            valid_match = debit == deposit and credit == 0
        else:
            valid_match = credit == withdrawal and debit == 0

        if not valid_match:
            connection.rollback()
            flash('The selected accounting amount does not match the bank transaction.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        cursor.execute(
            """
            UPDATE bank_statement_transactions
            SET
                matched_journal_line_id = %s,
                match_status = 'matched'
            WHERE statement_transaction_id = %s
            AND reconciliation_id = %s
            AND match_status = 'unmatched'
            AND matched_journal_line_id IS NULL
            """,
            (
                journal_line_id,
                statement_transaction_id,
                reconciliation_id
            )
        )

        if cursor.rowcount != 1:
            connection.rollback()
            flash('The transaction could not be matched. Please refresh the page.', 'error')
            return redirect(
                url_for(
                    'view_bank_reconciliation',
                    reconciliation_id=reconciliation_id
                )
            )

        connection.commit()

        flash('Bank statement transaction matched successfully.', 'success')

    except Error as e:
        if connection:
            connection.rollback()

        print('Match bank transaction error:', e)
        flash('Unable to match the bank transaction.', 'error')

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return redirect(
        url_for(
            'view_bank_reconciliation',
            reconciliation_id=reconciliation_id
        )
    )


# <Journals Module>


@app.route('/business-owner/journals')
def journals():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        cursor.execute(
            """
            SELECT
                je.journal_entry_id,
                je.entry_number,
                je.reference_number,
                je.entry_date,
                je.description,
                je.entry_status,
                je.created_at,
                je.reversal_of_journal_entry_id,

                CASE
                    WHEN je.reversal_of_journal_entry_id IS NOT NULL
                        THEN 'reversal'
                    WHEN EXISTS (
                        SELECT 1
                        FROM journal_entries reversal
                        WHERE reversal.reversal_of_journal_entry_id =
                              je.journal_entry_id
                        AND reversal.company_id = je.company_id
                    )
                        THEN 'reversed'
                    ELSE je.entry_status
                END AS display_status,

                (
                    SELECT reversal.journal_entry_id
                    FROM journal_entries reversal
                    WHERE reversal.reversal_of_journal_entry_id =
                          je.journal_entry_id
                    AND reversal.company_id = je.company_id
                    LIMIT 1
                ) AS reversal_journal_id,

                (
                    SELECT reversal.entry_number
                    FROM journal_entries reversal
                    WHERE reversal.reversal_of_journal_entry_id =
                          je.journal_entry_id
                    AND reversal.company_id = je.company_id
                    LIMIT 1
                ) AS reversal_entry_number,

                COALESCE(SUM(jl.debit), 0) AS total_debit,
                COALESCE(SUM(jl.credit), 0) AS total_credit

            FROM journal_entries je

            LEFT JOIN journal_lines jl
                ON jl.journal_entry_id = je.journal_entry_id

            WHERE je.company_id = %s

            GROUP BY
                je.journal_entry_id,
                je.company_id,
                je.entry_number,
                je.reference_number,
                je.entry_date,
                je.description,
                je.entry_status,
                je.created_at,
                je.reversal_of_journal_entry_id

            ORDER BY
                je.entry_date DESC,
                je.journal_entry_id DESC
            """,
            (company_id,)
        )

        journal_entries = cursor.fetchall()

        company_name = (
            company['trading_name']
            or company['registered_name']
            or 'Business name'
        )

        return render_template(
            'journals.html',
            company_name=company_name,
            journal_entries=journal_entries
        )

    except Error as e:
        print('Journals overview error:', e)
        flash('Unable to load journals.', 'error')
        return redirect(url_for('business_owner_dashboard'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


# <Create Journal>

@app.route('/business-owner/journals/create', methods=['GET', 'POST'])
def create_journal():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash(
            'You do not have permission to access this page.',
            'error'
        )
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()

        if request.method == 'POST':
            connection.start_transaction()

        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            if request.method == 'POST':
                connection.rollback()

            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        cursor.execute(
            """
            SELECT
                account_id,
                account_code,
                account_name,
                account_type
            FROM accounts
            WHERE company_id = %s
            AND account_status = 'active'
            ORDER BY account_code ASC
            """,
            (company_id,)
        )

        accounts = cursor.fetchall()

        company_name = (
            company['trading_name']
            or company['registered_name']
            or 'Business name'
        )

        if request.method == 'GET':
            return render_template(
                'create_journal.html',
                company_name=company_name,
                accounts=accounts
            )

        entry_date_text = request.form.get(
            'entry_date', ''
        ).strip()

        reference_number = request.form.get(
            'reference_number', ''
        ).strip() or None

        description = request.form.get(
            'description', ''
        ).strip() or None

        if reference_number and len(reference_number) > 100:
            connection.rollback()
            flash(
                'The reference number cannot exceed 100 characters.',
                'error'
            )
            return redirect(url_for('create_journal'))

        if description and len(description) > 255:
            connection.rollback()
            flash(
                'The description cannot exceed 255 characters.',
                'error'
            )
            return redirect(url_for('create_journal'))

        try:
            entry_date = date.fromisoformat(entry_date_text)
        except ValueError:
            connection.rollback()
            flash('Enter a valid journal date.', 'error')
            return redirect(url_for('create_journal'))

        account_ids = request.form.getlist('account_id[]')
        line_descriptions = request.form.getlist(
            'line_description[]'
        )
        debit_values = request.form.getlist('debit[]')
        credit_values = request.form.getlist('credit[]')

        row_count = max(
            len(account_ids),
            len(line_descriptions),
            len(debit_values),
            len(credit_values)
        )

        journal_lines = []

        for index in range(row_count):

            account_id_text = (
                account_ids[index].strip()
                if index < len(account_ids) else ''
            )

            line_description = (
                line_descriptions[index].strip()
                if index < len(line_descriptions) else ''
            )

            debit_text = (
                debit_values[index].strip()
                if index < len(debit_values) else ''
            )

            credit_text = (
                credit_values[index].strip()
                if index < len(credit_values) else ''
            )

            if not any([
                account_id_text,
                line_description,
                debit_text,
                credit_text
            ]):
                continue

            if not account_id_text.isdigit():
                connection.rollback()
                flash(
                    'Select an account for every completed journal line.',
                    'error'
                )
                return redirect(url_for('create_journal'))

            if line_description and len(line_description) > 255:
                connection.rollback()
                flash(
                    'A journal line description cannot exceed 255 characters.',
                    'error'
                )
                return redirect(url_for('create_journal'))

            try:
                debit = Decimal(debit_text or '0')
                credit = Decimal(credit_text or '0')

                if not debit.is_finite() or not credit.is_finite():
                    raise InvalidOperation

                if debit < 0 or credit < 0:
                    raise InvalidOperation

                if debit.as_tuple().exponent < -2:
                    raise InvalidOperation

                if credit.as_tuple().exponent < -2:
                    raise InvalidOperation

                maximum_amount = Decimal('9999999999999.99')

                if debit > maximum_amount or credit > maximum_amount:
                    raise InvalidOperation

            except (InvalidOperation, ValueError):
                connection.rollback()
                flash(
                    'Enter valid journal amounts with no more than '
                    'two decimal places.',
                    'error'
                )
                return redirect(url_for('create_journal'))

            if (
                (debit > 0 and credit > 0)
                or (debit == 0 and credit == 0)
            ):
                connection.rollback()
                flash(
                    'Each journal line must contain either a debit '
                    'or a credit amount.',
                    'error'
                )
                return redirect(url_for('create_journal'))

            cursor.execute(
                """
                SELECT account_id
                FROM accounts
                WHERE account_id = %s
                AND company_id = %s
                AND account_status = 'active'
                LIMIT 1
                """,
                (int(account_id_text), company_id)
            )

            account = cursor.fetchone()

            if not account:
                connection.rollback()
                flash(
                    'One of the selected accounts is invalid for this business.',
                    'error'
                )
                return redirect(url_for('create_journal'))

            journal_lines.append((
                int(account_id_text),
                line_description or None,
                debit,
                credit
            ))

        if len(journal_lines) < 2:
            connection.rollback()
            flash(
                'A journal must contain at least two completed accounting lines.',
                'error'
            )
            return redirect(url_for('create_journal'))

        # Lock the company row while generating the next journal number.
        cursor.execute(
            """
            SELECT company_id
            FROM companies
            WHERE company_id = %s
            FOR UPDATE
            """,
            (company_id,)
        )

        if not cursor.fetchone():
            connection.rollback()
            flash(
                'The selected business account could not be found.',
                'error'
            )
            return redirect(url_for('journals'))

        journal_prefix = f'JRN-{entry_date.year}-'

        cursor.execute(
            """
            SELECT COALESCE(
                MAX(
                    CAST(
                        SUBSTRING_INDEX(entry_number, '-', -1)
                        AS UNSIGNED
                    )
                ),
                0
            ) + 1 AS next_number
            FROM journal_entries
            WHERE company_id = %s
            AND entry_number LIKE %s
            """,
            (company_id, f'{journal_prefix}%')
        )

        next_number = cursor.fetchone()['next_number']

        entry_number = (
            f'{journal_prefix}{int(next_number):06d}'
        )

        cursor.execute(
            """
            INSERT INTO journal_entries (
                company_id,
                entry_number,
                reference_number,
                entry_date,
                description,
                entry_status,
                created_by_user_id
            )
            VALUES (%s, %s, %s, %s, %s, 'draft', %s)
            """,
            (
                company_id,
                entry_number,
                reference_number,
                entry_date,
                description,
                session['user_id']
            )
        )

        journal_entry_id = cursor.lastrowid

        cursor.executemany(
            """
            INSERT INTO journal_lines (
                journal_entry_id,
                account_id,
                line_description,
                debit,
                credit
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            [
                (
                    journal_entry_id,
                    account_id,
                    line_description,
                    debit,
                    credit
                )
                for account_id, line_description, debit, credit
                in journal_lines
            ]
        )

        connection.commit()

        flash(
            f'Journal {entry_number} has been saved as a draft.',
            'success'
        )

        return redirect(
            url_for(
                'view_journal',
                journal_entry_id=journal_entry_id
            )
        )

    except Error as e:
        if connection:
            connection.rollback()

        print('Create journal database error:', e)

        flash('Unable to save the journal.', 'error')

    except Exception as e:
        if connection:
            connection.rollback()

        print('Create journal unexpected error:', e)

        flash(
            'An unexpected error occurred while saving the journal.',
            'error'
        )

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return redirect(url_for('journals'))


# <View Journal>


@app.route('/business-owner/journals/<int:journal_entry_id>')
def view_journal(journal_entry_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        # Get journal information

        cursor.execute(
            """
            SELECT
                journal_entry_id,
                company_id,
                entry_number,
                reference_number,
                entry_date,
                description,
                entry_status,
                created_by_user_id,
                created_at,
                reversal_of_journal_entry_id
            FROM journal_entries
            WHERE journal_entry_id = %s
            AND company_id = %s
            LIMIT 1
            """,
            (journal_entry_id, company_id)
        )

        journal = cursor.fetchone()

        if not journal:
            flash('Journal not found.', 'error')
            return redirect(url_for('journals'))

        # Find reversal journal, if one exists

        cursor.execute(
            """
            SELECT
                journal_entry_id,
                entry_number,
                entry_date,
                description
            FROM journal_entries
            WHERE reversal_of_journal_entry_id = %s
            AND company_id = %s
            LIMIT 1
            """,
            (journal_entry_id, company_id)
        )

        reversal_journal = cursor.fetchone()

        # Find original journal if this is a reversal

        original_journal = None

        if journal['reversal_of_journal_entry_id']:

            cursor.execute(
                """
                SELECT
                    journal_entry_id,
                    entry_number
                FROM journal_entries
                WHERE journal_entry_id = %s
                AND company_id = %s
                LIMIT 1
                """,
                (
                    journal['reversal_of_journal_entry_id'],
                    company_id
                )
            )

            original_journal = cursor.fetchone()

        # Get journal accounting lines

        cursor.execute(
            """
            SELECT
                jl.journal_line_id,
                jl.account_id,
                jl.line_description,
                jl.debit,
                jl.credit,
                a.account_code,
                a.account_name,
                a.account_type
            FROM journal_lines jl
            INNER JOIN accounts a
                ON a.account_id = jl.account_id
                AND a.company_id = %s
            WHERE jl.journal_entry_id = %s
            ORDER BY jl.journal_line_id ASC
            """,
            (company_id, journal_entry_id)
        )

        journal_lines = cursor.fetchall()

        # Calculate journal totals

        total_debit = sum(
            (
                Decimal(str(line['debit'] or 0))
                for line in journal_lines
            ),
            Decimal('0.00')
        )

        total_credit = sum(
            (
                Decimal(str(line['credit'] or 0))
                for line in journal_lines
            ),
            Decimal('0.00')
        )

        return render_template(
            'view_journal.html',
            journal=journal,
            journal_lines=journal_lines,
            total_debit=total_debit,
            total_credit=total_credit,
            reversal_journal=reversal_journal,
            original_journal=original_journal,
            today=date.today().isoformat()
        )

    except Error as e:
        print('View journal error:', e)
        flash('Unable to open the journal.', 'error')
        return redirect(url_for('journals'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


# <Edit Draft Journal>

@app.route(
    '/business-owner/journals/<int:journal_entry_id>/edit',
    methods=['GET', 'POST']
)
def edit_journal(journal_entry_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to edit journals.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()

        if request.method == 'POST':
            connection.start_transaction()

        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor, session['user_id']
        )

        if not company:
            if request.method == 'POST':
                connection.rollback()

            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        cursor.execute(
            """
            SELECT
                journal_entry_id,
                company_id,
                entry_number,
                reference_number,
                entry_date,
                description,
                entry_status
            FROM journal_entries
            WHERE journal_entry_id = %s
            AND company_id = %s
            LIMIT 1
            """,
            (journal_entry_id, company_id)
        )

        journal = cursor.fetchone()

        if not journal:
            if request.method == 'POST':
                connection.rollback()

            flash('Journal not found.', 'error')
            return redirect(url_for('journals'))

        if journal['entry_status'] != 'draft':
            if request.method == 'POST':
                connection.rollback()

            flash('Only draft journals can be edited.', 'error')
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        cursor.execute(
            """
            SELECT
                account_id,
                account_code,
                account_name,
                account_type
            FROM accounts
            WHERE company_id = %s
            AND account_status = 'active'
            ORDER BY account_code ASC
            """,
            (company_id,)
        )

        accounts = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                jl.journal_line_id,
                jl.account_id,
                jl.line_description,
                jl.debit,
                jl.credit
            FROM journal_lines jl
            WHERE jl.journal_entry_id = %s
            ORDER BY jl.journal_line_id ASC
            """,
            (journal_entry_id,)
        )

        journal_lines = cursor.fetchall()

        company_name = (
            company['trading_name']
            or company['registered_name']
            or 'Business name'
        )

        if request.method == 'GET':
            return render_template(
                'edit_journal.html',
                journal=journal,
                journal_lines=journal_lines,
                accounts=accounts,
                company_name=company_name
            )

        # Lock and recheck the journal before changing it.
        cursor.execute(
            """
            SELECT entry_status
            FROM journal_entries
            WHERE journal_entry_id = %s
            AND company_id = %s
            FOR UPDATE
            """,
            (journal_entry_id, company_id)
        )

        locked_journal = cursor.fetchone()

        if not locked_journal:
            connection.rollback()
            flash('Journal not found.', 'error')
            return redirect(url_for('journals'))

        if locked_journal['entry_status'] != 'draft':
            connection.rollback()
            flash('Only draft journals can be edited.', 'error')
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        entry_date_text = request.form.get(
            'entry_date', ''
        ).strip()

        reference_number = request.form.get(
            'reference_number', ''
        ).strip() or None

        description = request.form.get(
            'description', ''
        ).strip() or None

        if reference_number and len(reference_number) > 100:
            connection.rollback()
            flash(
                'The reference number cannot exceed 100 characters.',
                'error'
            )
            return redirect(
                url_for(
                    'edit_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        if description and len(description) > 255:
            connection.rollback()
            flash(
                'The description cannot exceed 255 characters.',
                'error'
            )
            return redirect(
                url_for(
                    'edit_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        try:
            entry_date = date.fromisoformat(entry_date_text)
        except ValueError:
            connection.rollback()
            flash('Enter a valid journal date.', 'error')
            return redirect(
                url_for(
                    'edit_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        account_ids = request.form.getlist('account_id[]')
        line_descriptions = request.form.getlist(
            'line_description[]'
        )
        debit_values = request.form.getlist('debit[]')
        credit_values = request.form.getlist('credit[]')

        row_count = max(
            len(account_ids),
            len(line_descriptions),
            len(debit_values),
            len(credit_values)
        )

        updated_lines = []

        for index in range(row_count):

            account_id_text = (
                account_ids[index].strip()
                if index < len(account_ids) else ''
            )

            line_description = (
                line_descriptions[index].strip()
                if index < len(line_descriptions) else ''
            )

            debit_text = (
                debit_values[index].strip()
                if index < len(debit_values) else ''
            )

            credit_text = (
                credit_values[index].strip()
                if index < len(credit_values) else ''
            )

            if not any([
                account_id_text,
                line_description,
                debit_text,
                credit_text
            ]):
                continue

            if not account_id_text.isdigit():
                connection.rollback()
                flash(
                    'Select an account for every completed journal line.',
                    'error'
                )
                return redirect(
                    url_for(
                        'edit_journal',
                        journal_entry_id=journal_entry_id
                    )
                )

            if line_description and len(line_description) > 255:
                connection.rollback()
                flash(
                    'A journal line description cannot exceed 255 characters.',
                    'error'
                )
                return redirect(
                    url_for(
                        'edit_journal',
                        journal_entry_id=journal_entry_id
                    )
                )

            try:
                debit = Decimal(debit_text or '0')
                credit = Decimal(credit_text or '0')

                if not debit.is_finite() or not credit.is_finite():
                    raise InvalidOperation

                if debit < 0 or credit < 0:
                    raise InvalidOperation

                if debit.as_tuple().exponent < -2:
                    raise InvalidOperation

                if credit.as_tuple().exponent < -2:
                    raise InvalidOperation

                maximum_amount = Decimal('9999999999999.99')

                if debit > maximum_amount or credit > maximum_amount:
                    raise InvalidOperation

            except (InvalidOperation, ValueError):
                connection.rollback()
                flash(
                    'Enter valid amounts with no more than two decimal places.',
                    'error'
                )
                return redirect(
                    url_for(
                        'edit_journal',
                        journal_entry_id=journal_entry_id
                    )
                )

            if (
                (debit > 0 and credit > 0)
                or (debit == 0 and credit == 0)
            ):
                connection.rollback()
                flash(
                    'Each journal line must contain either a debit or a credit amount.',
                    'error'
                )
                return redirect(
                    url_for(
                        'edit_journal',
                        journal_entry_id=journal_entry_id
                    )
                )

            cursor.execute(
                """
                SELECT account_id
                FROM accounts
                WHERE account_id = %s
                AND company_id = %s
                AND account_status = 'active'
                LIMIT 1
                """,
                (int(account_id_text), company_id)
            )

            if not cursor.fetchone():
                connection.rollback()
                flash(
                    'One of the selected accounts is invalid for this business.',
                    'error'
                )
                return redirect(
                    url_for(
                        'edit_journal',
                        journal_entry_id=journal_entry_id
                    )
                )

            updated_lines.append((
                int(account_id_text),
                line_description or None,
                debit,
                credit
            ))

        if len(updated_lines) < 2:
            connection.rollback()
            flash(
                'A journal must contain at least two accounting lines.',
                'error'
            )
            return redirect(
                url_for(
                    'edit_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        cursor.execute(
            """
            UPDATE journal_entries
            SET
                reference_number = %s,
                entry_date = %s,
                description = %s
            WHERE journal_entry_id = %s
            AND company_id = %s
            AND entry_status = 'draft'
            """,
            (
                reference_number,
                entry_date,
                description,
                journal_entry_id,
                company_id
            )
        )

        if cursor.rowcount < 0:
            connection.rollback()
            flash('Unable to update the journal information.', 'error')
            return redirect(
                url_for(
                    'edit_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        cursor.execute(
            """
            DELETE FROM journal_lines
            WHERE journal_entry_id = %s
            """,
            (journal_entry_id,)
        )

        cursor.executemany(
            """
            INSERT INTO journal_lines (
                journal_entry_id,
                account_id,
                line_description,
                debit,
                credit
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            [
                (
                    journal_entry_id,
                    account_id,
                    line_description,
                    debit,
                    credit
                )
                for account_id, line_description, debit, credit
                in updated_lines
            ]
        )

        connection.commit()

        flash(
            f'Journal {journal["entry_number"]} has been updated successfully.',
            'success'
        )

        return redirect(
            url_for(
                'view_journal',
                journal_entry_id=journal_entry_id
            )
        )

    except Error as e:
        if connection:
            connection.rollback()

        print('Edit journal database error:', e)
        flash('Unable to update the journal.', 'error')

    except Exception as e:
        if connection:
            connection.rollback()

        print('Edit journal unexpected error:', e)
        flash(
            'An unexpected error occurred while updating the journal.',
            'error'
        )

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return redirect(
        url_for(
            'view_journal',
            journal_entry_id=journal_entry_id
        )
    )


# <Post Journal>

@app.route('/business-owner/journals/<int:journal_entry_id>/post', methods=['POST'])
def post_journal(journal_entry_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to perform this action.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None
    journal_url = url_for('view_journal', journal_entry_id=journal_entry_id)

    try:
        connection = get_db_connection()
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(cursor, session['user_id'])

        if not company:
            connection.rollback()
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        if not lock_accounting_company(cursor, company_id):
            connection.rollback()
            flash('Business account not found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        cursor.execute(
            """
            SELECT
                journal_entry_id,
                entry_number,
                entry_date,
                entry_status
            FROM journal_entries
            WHERE journal_entry_id = %s
              AND company_id = %s
            FOR UPDATE
            """,
            (journal_entry_id, company_id)
        )

        journal = cursor.fetchone()

        if not journal:
            connection.rollback()
            flash('Journal not found.', 'error')
            return redirect(url_for('journals'))

        if journal['entry_status'] != 'draft':
            connection.rollback()
            flash('Only draft journals can be posted.', 'error')
            return redirect(journal_url)

        if accounting_period_is_locked(cursor, company_id, journal['entry_date']):
            connection.rollback()
            flash(
                'This accounting period is locked. The journal is still a draft.',
                'error'
            )
            return redirect(journal_url)

        cursor.execute(
            """
            SELECT
                COUNT(*) AS line_count,
                COALESCE(SUM(jl.debit), 0) AS total_debit,
                COALESCE(SUM(jl.credit), 0) AS total_credit,
                SUM(
                    CASE
                        WHEN jl.debit IS NULL
                          OR jl.credit IS NULL
                          OR jl.debit < 0
                          OR jl.credit < 0
                          OR (jl.debit > 0 AND jl.credit > 0)
                          OR (jl.debit = 0 AND jl.credit = 0)
                        THEN 1
                        ELSE 0
                    END
                ) AS invalid_line_count,
                SUM(
                    CASE
                        WHEN a.account_id IS NULL THEN 1
                        ELSE 0
                    END
                ) AS invalid_account_count
            FROM journal_lines AS jl
            LEFT JOIN accounts AS a
                ON a.account_id = jl.account_id
               AND a.company_id = %s
               AND a.account_status = 'active'
            WHERE jl.journal_entry_id = %s
            """,
            (company_id, journal_entry_id)
        )

        totals = cursor.fetchone()
        total_debit = Decimal(str(totals['total_debit']))
        total_credit = Decimal(str(totals['total_credit']))

        if totals['line_count'] < 2:
            connection.rollback()
            flash('A journal must contain at least two lines.', 'error')
            return redirect(journal_url)

        if totals['invalid_line_count']:
            connection.rollback()
            flash('The journal contains invalid debit or credit lines.', 'error')
            return redirect(journal_url)

        if totals['invalid_account_count']:
            connection.rollback()
            flash(
                'The journal contains an account that does not belong '
                'to this business or is inactive.',
                'error'
            )
            return redirect(journal_url)

        if total_debit <= 0 or total_debit != total_credit:
            connection.rollback()
            flash(
                'This journal cannot be posted because total '
                'debits must equal total credits.',
                'error'
            )
            return redirect(journal_url)

        cursor.execute(
            """
            UPDATE journal_entries
            SET entry_status = 'posted'
            WHERE journal_entry_id = %s
              AND company_id = %s
              AND entry_status = 'draft'
            """,
            (journal_entry_id, company_id)
        )

        if cursor.rowcount != 1:
            connection.rollback()
            flash(
                'The journal could not be posted. Please refresh and try again.',
                'error'
            )
            return redirect(journal_url)

        connection.commit()
        flash(f'Journal {journal["entry_number"]} has been posted successfully.', 'success')

    except Error as e:
        if connection:
            connection.rollback()

        print('Post journal error:', e)
        flash('Unable to post the journal.', 'error')

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return redirect(journal_url)


# <Reverse Journal>

@app.route('/business-owner/journals/<int:journal_entry_id>/reverse', methods=['POST'])
def reverse_journal(journal_entry_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to reverse journals.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        connection.start_transaction()

        cursor = connection.cursor(dictionary=True)

        company = get_active_business_company(
            cursor,
            session['user_id']
        )

        if not company:
            connection.rollback()
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = company['company_id']

        # Lock the company row to prevent concurrent journal number generation

        cursor.execute(
            """
            SELECT company_id
            FROM companies
            WHERE company_id = %s
            FOR UPDATE
            """,
            (company_id,)
        )

        if not cursor.fetchone():
            connection.rollback()
            flash('Business account not found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        # Get and lock the original journal

        cursor.execute(
            """
            SELECT
                journal_entry_id,
                entry_number,
                entry_date,
                description,
                entry_status,
                reversal_of_journal_entry_id
            FROM journal_entries
            WHERE journal_entry_id = %s
            AND company_id = %s
            FOR UPDATE
            """,
            (journal_entry_id, company_id)
        )

        original_journal = cursor.fetchone()

        if not original_journal:
            connection.rollback()
            flash('Journal entry not found.', 'error')
            return redirect(url_for('journals'))

        if original_journal['entry_status'] != 'posted':
            connection.rollback()
            flash(
                'Only posted journals can be reversed.',
                'error'
            )
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        if original_journal['reversal_of_journal_entry_id'] is not None:
            connection.rollback()
            flash(
                'A reversal journal cannot itself be reversed.',
                'error'
            )
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        cursor.execute(
            """
            SELECT run_id FROM payroll_ledger_postings
            WHERE company_id = %s AND journal_entry_id = %s
            UNION ALL
            SELECT run_id FROM payroll_payments
            WHERE company_id = %s AND journal_entry_id = %s
            LIMIT 1
            """,
            (company_id, journal_entry_id, company_id, journal_entry_id)
        )
        if cursor.fetchone():
            connection.rollback()
            flash('Payroll journals require a payroll correction.', 'error')
            return redirect(url_for('view_journal', journal_entry_id=journal_entry_id))

        cursor.execute(
            """
            SELECT customer_transaction_id FROM customer_transactions
            WHERE company_id = %s AND journal_entry_id = %s
            LIMIT 1
            """,
            (company_id, journal_entry_id)
        )
        if cursor.fetchone():
            connection.rollback()
            flash('Customer journals must be corrected through the customer workflow.', 'error')
            return redirect(url_for('view_journal', journal_entry_id=journal_entry_id))

        cursor.execute(
            """
            SELECT supplier_bill_id FROM supplier_bills
            WHERE company_id = %s AND journal_entry_id = %s
            UNION ALL
            SELECT supplier_bill_id FROM supplier_payments
            WHERE company_id = %s AND journal_entry_id = %s
            UNION ALL
            SELECT supplier_bill_id FROM supplier_credit_notes
            WHERE company_id = %s AND journal_entry_id = %s
            LIMIT 1
            """,
            (company_id, journal_entry_id, company_id, journal_entry_id,
             company_id, journal_entry_id)
        )
        if cursor.fetchone():
            connection.rollback()
            flash('Supplier journals must be corrected through the supplier workflow.', 'error')
            return redirect(url_for('view_journal', journal_entry_id=journal_entry_id))

        cursor.execute(
            """
            SELECT stock_movement_id FROM stock_movements
            WHERE company_id = %s AND journal_entry_id = %s
            """,
            (company_id, journal_entry_id)
        )
        if cursor.fetchone():
            connection.rollback()
            flash('Stock movement journals cannot be reversed here.', 'error')
            return redirect(url_for('view_journal', journal_entry_id=journal_entry_id))

        cursor.execute(
            """
            SELECT recognition_id FROM vat_cash_recognitions
            WHERE company_id = %s AND vat_journal_id = %s
            LIMIT 1
            """,
            (company_id, journal_entry_id)
        )
        if cursor.fetchone():
            connection.rollback()
            flash('VAT recognition journals must be corrected through the payment workflow.', 'error')
            return redirect(url_for('view_journal', journal_entry_id=journal_entry_id))

        # Check whether this journal has already been reversed

        cursor.execute(
            """
            SELECT
                journal_entry_id,
                entry_number
            FROM journal_entries
            WHERE reversal_of_journal_entry_id = %s
            AND company_id = %s
            """,
            (journal_entry_id, company_id)
        )

        existing_reversal = cursor.fetchone()

        if existing_reversal:
            connection.rollback()
            flash(
                'This journal has already been reversed.',
                'error'
            )
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        # Validate reversal date and reason

        reversal_date_text = request.form.get(
            'reversal_date', ''
        ).strip()

        reversal_reason = request.form.get(
            'reversal_reason', ''
        ).strip()

        try:
            reversal_date = datetime.strptime(
                reversal_date_text,
                '%Y-%m-%d'
            ).date()

        except ValueError:
            connection.rollback()
            flash('Enter a valid reversal date.', 'error')
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        if accounting_period_is_locked(cursor, company_id, reversal_date):
            connection.rollback()
            flash('The reversal date is in a locked accounting period.', 'error')
            return redirect(url_for('view_journal', journal_entry_id=journal_entry_id))

        if not reversal_reason:
            connection.rollback()
            flash(
                'Enter a reason for reversing this journal.',
                'error'
            )
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        if len(reversal_reason) > 150:
            connection.rollback()
            flash(
                'The reversal reason cannot exceed 150 characters.',
                'error'
            )
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        # Get original journal lines and validate accounts

        cursor.execute(
            """
            SELECT
                jl.account_id,
                jl.line_description,
                jl.debit,
                jl.credit,
                a.account_id AS valid_account_id
            FROM journal_lines jl
            LEFT JOIN accounts a
                ON a.account_id = jl.account_id
                AND a.company_id = %s
                AND a.account_status = 'active'
            WHERE jl.journal_entry_id = %s
            ORDER BY jl.journal_line_id
            """,
            (company_id, journal_entry_id)
        )

        original_lines = cursor.fetchall()

        if len(original_lines) < 2:
            connection.rollback()
            flash(
                'The original journal does not contain enough lines to reverse.',
                'error'
            )
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        total_debit = Decimal('0.00')
        total_credit = Decimal('0.00')

        for line in original_lines:

            if line['valid_account_id'] is None:
                connection.rollback()
                flash(
                    'The original journal contains an invalid or inactive account.',
                    'error'
                )
                return redirect(
                    url_for(
                        'view_journal',
                        journal_entry_id=journal_entry_id
                    )
                )

            debit = Decimal(str(line['debit'] or 0))
            credit = Decimal(str(line['credit'] or 0))

            if (
                debit < 0
                or credit < 0
                or (debit > 0 and credit > 0)
                or (debit == 0 and credit == 0)
            ):
                connection.rollback()
                flash(
                    'The original journal contains an invalid line.',
                    'error'
                )
                return redirect(
                    url_for(
                        'view_journal',
                        journal_entry_id=journal_entry_id
                    )
                )

            total_debit += debit
            total_credit += credit

        if (
            total_debit <= 0
            or total_debit != total_credit
        ):
            connection.rollback()
            flash(
                'The original journal is not balanced and cannot be reversed.',
                'error'
            )
            return redirect(
                url_for(
                    'view_journal',
                    journal_entry_id=journal_entry_id
                )
            )

        # Generate the next journal number

        cursor.execute(
            """
            SELECT COALESCE(
                MAX(
                    CAST(
                        SUBSTRING_INDEX(entry_number, '-', -1)
                        AS UNSIGNED
                    )
                ),
                0
            ) AS last_number
            FROM journal_entries
            WHERE company_id = %s
            AND entry_number LIKE %s
            """,
            (
                company_id,
                f'JRN-{reversal_date.year}-%'
            )
        )

        last_number = cursor.fetchone()['last_number']

        sequence = int(last_number or 0) + 1

        reversal_number = (
            f'JRN-{reversal_date.year}-{sequence:06d}'
        )

        # Create reversal description

        reversal_description = (
            f'Reversal of {original_journal["entry_number"]}'
            f' - {reversal_reason}'
        )

        # Create the new posted reversal journal

        cursor.execute(
            """
            INSERT INTO journal_entries (
                company_id,
                entry_number,
                reference_number,
                entry_date,
                description,
                entry_status,
                created_by_user_id,
                reversal_of_journal_entry_id
            )
            VALUES (%s, %s, %s, %s, %s, 'posted', %s, %s)
            """,
            (
                company_id,
                reversal_number,
                original_journal['entry_number'],
                reversal_date,
                reversal_description,
                session['user_id'],
                journal_entry_id
            )
        )

        reversal_journal_id = cursor.lastrowid

        # Reverse the debit and credit amounts

        reversal_lines = []

        for line in original_lines:

            reversal_lines.append((
                reversal_journal_id,
                line['account_id'],
                line['line_description'],
                line['credit'],
                line['debit']
            ))

        cursor.executemany(
            """
            INSERT INTO journal_lines (
                journal_entry_id,
                account_id,
                line_description,
                debit,
                credit
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            reversal_lines
        )

        connection.commit()

        flash(
            f'Journal reversed successfully. Reversal number: {reversal_number}.',
            'success'
        )

        return redirect(
            url_for(
                'view_journal',
                journal_entry_id=reversal_journal_id
            )
        )

    except Error as e:

        if connection:
            connection.rollback()

        print('Journal reversal database error:', e)

        flash(
            'The journal could not be reversed.',
            'error'
        )

    except Exception as e:

        if connection:
            connection.rollback()

        print('Journal reversal error:', e)

        flash(
            'An unexpected error occurred while reversing the journal.',
            'error'
        )

    finally:

        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return redirect(
        url_for(
            'view_journal',
            journal_entry_id=journal_entry_id
        )
    )

# <Customers and Debtors>

@app.route('/business-owner/customers')
def customers():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        search = request.args.get('search', '').strip()
        selected_status = request.args.get('status', 'active').strip().lower()

        allowed_statuses = {'active', 'inactive', 'blocked'}

        sql = """
            SELECT
                c.customer_id,
                c.customer_code,
                c.customer_type,
                c.first_name,
                c.last_name,
                c.registered_name,
                c.trading_name,
                c.email,
                c.phone_number,
                c.credit_limit,
                c.customer_status,
                pt.term_name AS payment_term
            FROM customers c
            LEFT JOIN company_payment_terms pt
                ON c.company_id = pt.company_id
                AND c.payment_term_id = pt.payment_term_id
                AND pt.party_type = 'customer'
            WHERE c.company_id = %s
        """

        parameters = [company_id]

        if search:
            sql += """
                AND (
                    c.customer_code LIKE %s
                    OR c.first_name LIKE %s
                    OR c.last_name LIKE %s
                    OR c.registered_name LIKE %s
                    OR c.trading_name LIKE %s
                    OR c.email LIKE %s
                    OR c.phone_number LIKE %s
                )
            """

            search_value = f'%{search}%'

            parameters.extend([
                search_value,
                search_value,
                search_value,
                search_value,
                search_value,
                search_value,
                search_value
            ])

        if selected_status in allowed_statuses:
            sql += " AND c.customer_status = %s"
            parameters.append(selected_status)

        sql += " ORDER BY c.created_at DESC, c.customer_id DESC"

        cursor.execute(sql, tuple(parameters))
        customer_records = cursor.fetchall()

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        return render_template(
            'customers.html',
            customers=customer_records,
            company_name=company_name,
            search=search,
            selected_status=selected_status
        )

    except Error as e:
        print('Customers database error:', e)
        flash('Unable to load the customer records.', 'error')
        return redirect(url_for('business_owner_dashboard'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

# <Add Customer>

@app.route('/business-owner/customers/add', methods=['GET', 'POST'])
def add_customer():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        cursor.execute("""
            SELECT payment_term_id, term_name, credit_days
            FROM company_payment_terms
            WHERE company_id = %s
              AND party_type = 'customer'
              AND term_status = 'active'
            ORDER BY is_default DESC, term_name
        """, (company_id,))

        payment_terms = cursor.fetchall()

        cursor.execute("""
            SELECT account_id
            FROM accounts
            WHERE company_id = %s
              AND account_code = '1100'
              AND account_status = 'active'
            LIMIT 1
        """, (company_id,))

        control_account = cursor.fetchone()

        if not control_account:
            flash(
                'The Accounts Receivable control account (1100) '
                'could not be found.',
                'error'
            )
            return redirect(url_for('customers'))

        if request.method == 'POST':

            customer_code = request.form.get('customer_code', '').strip()
            customer_type = request.form.get('customer_type', '').strip()

            first_name = request.form.get('first_name', '').strip()
            last_name = request.form.get('last_name', '').strip()

            registered_name = request.form.get(
                'registered_name', ''
            ).strip()

            trading_name = request.form.get(
                'trading_name', ''
            ).strip()

            registration_number = request.form.get(
                'registration_number', ''
            ).strip()

            id_number = request.form.get('id_number', '').strip()
            vat_number = request.form.get('vat_number', '').strip()

            contact_person = request.form.get(
                'contact_person', ''
            ).strip()

            email = request.form.get('email', '').strip()
            phone_number = request.form.get('phone_number', '').strip()

            alternative_phone = request.form.get(
                'alternative_phone', ''
            ).strip()

            physical_address = request.form.get(
                'physical_address', ''
            ).strip()

            physical_city = request.form.get(
                'physical_city', ''
            ).strip()

            physical_province = request.form.get(
                'physical_province', ''
            ).strip()

            physical_postal_code = request.form.get(
                'physical_postal_code', ''
            ).strip()

            postal_address = request.form.get(
                'postal_address', ''
            ).strip()

            postal_city = request.form.get(
                'postal_city', ''
            ).strip()

            postal_province = request.form.get(
                'postal_province', ''
            ).strip()

            postal_code = request.form.get(
                'postal_code', ''
            ).strip()

            payment_term_value = request.form.get(
                'payment_term_id', ''
            ).strip()

            credit_limit_value = request.form.get(
                'credit_limit', '0'
            ).strip()

            notes = request.form.get('notes', '').strip()

            if not customer_code:
                flash('Customer code is required.', 'error')
                return redirect(url_for('add_customer'))

            if customer_type not in ('individual', 'business'):
                flash('Please select a valid customer type.', 'error')
                return redirect(url_for('add_customer'))

            if customer_type == 'individual':
                if not first_name or not last_name:
                    flash(
                        'First name and last name are required '
                        'for individual customers.',
                        'error'
                    )
                    return redirect(url_for('add_customer'))

                registered_name = None
                trading_name = None
                registration_number = None

            if customer_type == 'business':
                if not registered_name:
                    flash(
                        'Registered business name is required.',
                        'error'
                    )
                    return redirect(url_for('add_customer'))

                first_name = None
                last_name = None
                id_number = None

            try:
                credit_limit = Decimal(credit_limit_value)

                if credit_limit < 0:
                    raise InvalidOperation

            except (InvalidOperation, ValueError):
                flash('Please enter a valid credit limit.', 'error')
                return redirect(url_for('add_customer'))

            payment_term_id = None

            if payment_term_value:
                try:
                    payment_term_id = int(payment_term_value)
                except ValueError:
                    flash('Invalid payment term selected.', 'error')
                    return redirect(url_for('add_customer'))

                cursor.execute("""
                    SELECT payment_term_id
                    FROM company_payment_terms
                    WHERE payment_term_id = %s
                      AND company_id = %s
                      AND party_type = 'customer'
                      AND term_status = 'active'
                """, (payment_term_id, company_id))

                if not cursor.fetchone():
                    flash('Invalid customer payment term.', 'error')
                    return redirect(url_for('add_customer'))

            cursor.execute("""
                SELECT customer_id
                FROM customers
                WHERE company_id = %s
                  AND customer_code = %s
            """, (company_id, customer_code))

            if cursor.fetchone():
                flash(
                    'This customer code is already in use.',
                    'error'
                )
                return redirect(url_for('add_customer'))

            cursor.execute("""
                INSERT INTO customers (
                    company_id,
                    customer_code,
                    customer_type,
                    first_name,
                    last_name,
                    registered_name,
                    trading_name,
                    registration_number,
                    id_number,
                    vat_number,
                    contact_person,
                    email,
                    phone_number,
                    alternative_phone,
                    physical_address,
                    physical_city,
                    physical_province,
                    physical_postal_code,
                    postal_address,
                    postal_city,
                    postal_province,
                    postal_code,
                    payment_term_id,
                    credit_limit,
                    control_account_id,
                    customer_status,
                    notes,
                    created_by_user_id
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, 'active', %s, %s
                )
            """, (
                company_id,
                customer_code,
                customer_type,
                first_name or None,
                last_name or None,
                registered_name or None,
                trading_name or None,
                registration_number or None,
                id_number or None,
                vat_number or None,
                contact_person or None,
                email or None,
                phone_number or None,
                alternative_phone or None,
                physical_address or None,
                physical_city or None,
                physical_province or None,
                physical_postal_code or None,
                postal_address or None,
                postal_city or None,
                postal_province or None,
                postal_code or None,
                payment_term_id,
                credit_limit,
                control_account['account_id'],
                notes or None,
                session['user_id']
            ))

            connection.commit()

            flash('Customer successfully added.', 'success')
            return redirect(url_for('customers'))

        return render_template(
            'add_customer.html',
            payment_terms=payment_terms
        )

    except Error as e:
        if connection:
            connection.rollback()

        print('Add customer database error:', e)
        flash('Unable to save the customer. Please try again.', 'error')
        return redirect(url_for('customers'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

# <View Customer>

@app.route('/business-owner/customers/<int:customer_id>')
def view_customer(customer_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        cursor.execute("""
            SELECT
                c.*,
                pt.term_name AS payment_term,
                pt.credit_days,
                a.account_code AS control_account_code,
                a.account_name AS control_account_name
            FROM customers c

            LEFT JOIN company_payment_terms pt
                ON c.company_id = pt.company_id
                AND c.payment_term_id = pt.payment_term_id

            LEFT JOIN accounts a
                ON c.company_id = a.company_id
                AND c.control_account_id = a.account_id

            WHERE c.customer_id = %s
              AND c.company_id = %s

            LIMIT 1
        """, (customer_id, company_id))

        customer = cursor.fetchone()

        if not customer:
            flash('Customer record was not found.', 'error')
            return redirect(url_for('customers'))

        cursor.execute("""
            SELECT
                ct.customer_transaction_id,
                ct.transaction_number,
                ct.transaction_type,
                ct.transaction_date,
                ct.due_date,
                ct.reference_number,
                ct.description,
                ct.debit_amount,
                ct.credit_amount,
                ct.transaction_status,
                je.entry_number AS journal_entry_number

            FROM customer_transactions ct

            LEFT JOIN journal_entries je
                ON je.journal_entry_id = ct.journal_entry_id
                AND je.company_id = ct.company_id

            WHERE ct.customer_id = %s
              AND ct.company_id = %s

            ORDER BY
                ct.transaction_date ASC,
                ct.customer_transaction_id ASC
        """, (customer_id, company_id))

        transactions = cursor.fetchall()

        running_balance = Decimal('0.00')

        for transaction in transactions:

            debit = Decimal(
                str(transaction['debit_amount'] or 0)
            )

            credit = Decimal(
                str(transaction['credit_amount'] or 0)
            )

            if transaction['transaction_status'] == 'posted':
                running_balance += debit - credit

            transaction['running_balance'] = running_balance

        transactions.reverse()

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        return render_template(
            'view_customer.html',
            customer=customer,
            transactions=transactions,
            company_name=company_name
        )

    except Error as e:
        print('View customer database error:', e)
        flash('Unable to load customer details.', 'error')
        return redirect(url_for('customers'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


# <Edit Customer>

@app.route('/business-owner/customers/<int:customer_id>/edit', methods=['GET', 'POST'])
def edit_customer(customer_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        if request.method == 'POST':
            connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        cursor.execute("""
            SELECT *
            FROM customers
            WHERE customer_id = %s
              AND company_id = %s
        """, (customer_id, company_id))

        customer = cursor.fetchone()

        if not customer:
            flash('Customer not found.', 'error')
            return redirect(url_for('customers'))

        cursor.execute("""
            SELECT payment_term_id, term_name, credit_days
            FROM company_payment_terms
            WHERE company_id = %s
              AND party_type = 'customer'
              AND term_status = 'active'
            ORDER BY is_default DESC, term_name
        """, (company_id,))

        payment_terms = cursor.fetchall()

        if request.method == 'POST':

            customer_code = request.form.get(
                'customer_code', ''
            ).strip()

            customer_type = request.form.get(
                'customer_type', ''
            ).strip()

            first_name = request.form.get(
                'first_name', ''
            ).strip()

            last_name = request.form.get(
                'last_name', ''
            ).strip()

            registered_name = request.form.get(
                'registered_name', ''
            ).strip()

            trading_name = request.form.get(
                'trading_name', ''
            ).strip()

            registration_number = request.form.get(
                'registration_number', ''
            ).strip()

            id_number = request.form.get(
                'id_number', ''
            ).strip()

            vat_number = request.form.get(
                'vat_number', ''
            ).strip()

            contact_person = request.form.get(
                'contact_person', ''
            ).strip()

            email = request.form.get('email', '').strip()
            phone_number = request.form.get(
                'phone_number', ''
            ).strip()

            alternative_phone = request.form.get(
                'alternative_phone', ''
            ).strip()

            physical_address = request.form.get(
                'physical_address', ''
            ).strip()

            physical_city = request.form.get(
                'physical_city', ''
            ).strip()

            physical_province = request.form.get(
                'physical_province', ''
            ).strip()

            physical_postal_code = request.form.get(
                'physical_postal_code', ''
            ).strip()

            postal_address = request.form.get(
                'postal_address', ''
            ).strip()

            postal_city = request.form.get(
                'postal_city', ''
            ).strip()

            postal_province = request.form.get(
                'postal_province', ''
            ).strip()

            postal_code = request.form.get(
                'postal_code', ''
            ).strip()

            payment_term_value = request.form.get(
                'payment_term_id', ''
            ).strip()

            credit_limit_value = request.form.get(
                'credit_limit', '0'
            ).strip()

            notes = request.form.get('notes', '').strip()

            if not customer_code:
                flash('Customer code is required.', 'error')
                return redirect(
                    url_for('edit_customer', customer_id=customer_id)
                )

            if customer_type not in ('individual', 'business'):
                flash('Please select a valid customer type.', 'error')
                return redirect(
                    url_for('edit_customer', customer_id=customer_id)
                )

            if customer_type == 'individual':

                if not first_name or not last_name:
                    flash(
                        'First name and last name are required '
                        'for individual customers.',
                        'error'
                    )
                    return redirect(
                        url_for('edit_customer', customer_id=customer_id)
                    )

                registered_name = None
                trading_name = None
                registration_number = None

            if customer_type == 'business':

                if not registered_name:
                    flash(
                        'Registered business name is required.',
                        'error'
                    )
                    return redirect(
                        url_for('edit_customer', customer_id=customer_id)
                    )

                first_name = None
                last_name = None
                id_number = None

            try:
                credit_limit = Decimal(credit_limit_value)

                if credit_limit < 0:
                    raise InvalidOperation

            except (InvalidOperation, ValueError):
                flash('Please enter a valid credit limit.', 'error')
                return redirect(
                    url_for('edit_customer', customer_id=customer_id)
                )

            payment_term_id = None

            if payment_term_value:
                try:
                    payment_term_id = int(payment_term_value)

                except ValueError:
                    flash('Invalid payment term selected.', 'error')
                    return redirect(
                        url_for('edit_customer', customer_id=customer_id)
                    )

                cursor.execute("""
                    SELECT payment_term_id
                    FROM company_payment_terms
                    WHERE payment_term_id = %s
                      AND company_id = %s
                      AND party_type = 'customer'
                      AND term_status = 'active'
                """, (payment_term_id, company_id))

                if not cursor.fetchone():
                    flash('Invalid customer payment term.', 'error')
                    return redirect(
                        url_for('edit_customer', customer_id=customer_id)
                    )

            cursor.execute("""
                SELECT customer_id
                FROM customers
                WHERE company_id = %s
                  AND customer_code = %s
                  AND customer_id <> %s
            """, (company_id, customer_code, customer_id))

            if cursor.fetchone():
                flash(
                    'This customer code is already in use.',
                    'error'
                )
                return redirect(
                    url_for('edit_customer', customer_id=customer_id)
                )

            cursor.execute("""
                UPDATE customers
                SET
                    customer_code = %s,
                    customer_type = %s,
                    first_name = %s,
                    last_name = %s,
                    registered_name = %s,
                    trading_name = %s,
                    registration_number = %s,
                    id_number = %s,
                    vat_number = %s,
                    contact_person = %s,
                    email = %s,
                    phone_number = %s,
                    alternative_phone = %s,
                    physical_address = %s,
                    physical_city = %s,
                    physical_province = %s,
                    physical_postal_code = %s,
                    postal_address = %s,
                    postal_city = %s,
                    postal_province = %s,
                    postal_code = %s,
                    payment_term_id = %s,
                    credit_limit = %s,
                    notes = %s
                WHERE customer_id = %s
                  AND company_id = %s
            """, (
                customer_code,
                customer_type,
                first_name or None,
                last_name or None,
                registered_name or None,
                trading_name or None,
                registration_number or None,
                id_number or None,
                vat_number or None,
                contact_person or None,
                email or None,
                phone_number or None,
                alternative_phone or None,
                physical_address or None,
                physical_city or None,
                physical_province or None,
                physical_postal_code or None,
                postal_address or None,
                postal_city or None,
                postal_province or None,
                postal_code or None,
                payment_term_id,
                credit_limit,
                notes or None,
                customer_id,
                company_id
            ))

            connection.commit()

            flash('Customer details successfully updated.', 'success')

            return redirect(
                url_for('view_customer', customer_id=customer_id)
            )

        return render_template(
            'edit_customer.html',
            customer=customer,
            payment_terms=payment_terms
        )

    except Error as e:
        if connection:
            connection.rollback()

        print('Edit customer database error:', e)

        flash(
            'Unable to update the customer. Please try again.',
            'error'
        )

        return redirect(url_for('customers'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()


# <Deactivate customer>

@app.route('/business-owner/customers/<int:customer_id>/deactivate', methods=['POST'])
def deactivate_customer(customer_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to perform this action.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        cursor.execute("""
            SELECT customer_id, customer_status
            FROM customers
            WHERE customer_id = %s
              AND company_id = %s
            LIMIT 1
        """, (customer_id, company_id))

        customer = cursor.fetchone()

        if not customer:
            flash('Customer record was not found.', 'error')
            return redirect(url_for('customers'))

        if customer['customer_status'] == 'inactive':
            flash('This customer is already inactive.', 'error')
            return redirect(url_for(
                'view_customer',
                customer_id=customer_id
            ))

        if customer['customer_status'] == 'blocked':
            flash('A blocked customer cannot be deactivated using this action.', 'error')
            return redirect(url_for(
                'view_customer',
                customer_id=customer_id
            ))

        cursor.execute("""
            UPDATE customers
            SET customer_status = 'inactive'
            WHERE customer_id = %s
              AND company_id = %s
              AND customer_status = 'active'
        """, (customer_id, company_id))

        connection.commit()

        if cursor.rowcount == 1:
            flash('Customer successfully deactivated.', 'success')
        else:
            flash('Customer status could not be updated.', 'error')

        return redirect(url_for(
            'view_customer',
            customer_id=customer_id
        ))

    except Error as e:
        if connection:
            connection.rollback()

        print('Deactivate customer database error:', e)
        flash('Unable to deactivate customer.', 'error')

        return redirect(url_for('customers'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

# <Customer Statement>

@app.route('/business-owner/customers/<int:customer_id>/statement')
def customer_statement(customer_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        cursor.execute("""
            SELECT *
            FROM customers
            WHERE customer_id = %s
              AND company_id = %s
            LIMIT 1
        """, (customer_id, company_id))

        customer = cursor.fetchone()

        if not customer:
            flash('Customer record was not found.', 'error')
            return redirect(url_for('customers'))

        today = date.today()

        start_date_value = request.args.get('start_date', '')
        end_date_value = request.args.get('end_date', '')

        try:
            if start_date_value:
                start_date = datetime.strptime(
                    start_date_value, '%Y-%m-%d'
                ).date()
            else:
                start_date = today.replace(day=1)

            if end_date_value:
                end_date = datetime.strptime(
                    end_date_value, '%Y-%m-%d'
                ).date()
            else:
                end_date = today

            if start_date > end_date:
                flash('The start date cannot be after the end date.', 'error')
                return redirect(
                    url_for('view_customer', customer_id=customer_id)
                )

        except ValueError:
            flash('Please select valid statement dates.', 'error')
            return redirect(
                url_for('view_customer', customer_id=customer_id)
            )

        cursor.execute("""
            SELECT
                COALESCE(SUM(debit_amount - credit_amount), 0)
                AS opening_balance
            FROM customer_transactions
            WHERE customer_id = %s
              AND company_id = %s
              AND transaction_status = 'posted'
              AND transaction_date < %s
        """, (customer_id, company_id, start_date))

        opening_result = cursor.fetchone()

        opening_balance = Decimal(
            str(opening_result['opening_balance'] or 0)
        )

        cursor.execute("""
            SELECT
                customer_transaction_id,
                transaction_number,
                transaction_type,
                transaction_date,
                due_date,
                reference_number,
                description,
                debit_amount,
                credit_amount,
                journal_entry_id

            FROM customer_transactions

            WHERE customer_id = %s
              AND company_id = %s
              AND transaction_status = 'posted'
              AND transaction_date BETWEEN %s AND %s

            ORDER BY
                transaction_date ASC,
                customer_transaction_id ASC
        """, (
            customer_id,
            company_id,
            start_date,
            end_date
        ))

        transactions = cursor.fetchall()

        running_balance = opening_balance

        for transaction in transactions:

            debit = Decimal(
                str(transaction['debit_amount'] or 0)
            )

            credit = Decimal(
                str(transaction['credit_amount'] or 0)
            )

            running_balance += debit - credit

            transaction['running_balance'] = running_balance

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        return render_template(
            'customer_statement.html',
            customer=customer,
            transactions=transactions,
            company_name=company_name,
            start_date=start_date,
            end_date=end_date,
            opening_balance=opening_balance,
            closing_balance=running_balance
        )

    except Error as e:
        print('Customer statement database error:', e)
        flash('Unable to generate the customer statement.', 'error')
        return redirect(url_for('view_customer', customer_id=customer_id))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

# <Customer Age Analysis>

@app.route('/business-owner/customers/age-analysis')
def customer_age_analysis():

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']

        report_date_value = request.args.get('report_date', '')

        try:
            if report_date_value:
                report_date = datetime.strptime(
                    report_date_value, '%Y-%m-%d'
                ).date()
            else:
                report_date = date.today()

        except ValueError:
            flash('Please select a valid reporting date.', 'error')
            return redirect(url_for('customers'))

        cursor.execute("""
            SELECT
                customer_id,
                customer_code,
                customer_type,
                first_name,
                last_name,
                registered_name,
                trading_name,
                customer_status,
                opening_balance,
                opening_balance_date

            FROM customers

            WHERE company_id = %s

            ORDER BY customer_code ASC
        """, (company_id,))

        customers_list = cursor.fetchall()

        customer_lookup = {}

        for customer in customers_list:

            customer['age_buckets'] = {
                'current': Decimal('0.00'),
                '30_days': Decimal('0.00'),
                '60_days': Decimal('0.00'),
                '90_days': Decimal('0.00'),
                '120_plus': Decimal('0.00')
            }

            customer['total_outstanding'] = Decimal('0.00')
            customer['unallocated_receipts'] = Decimal('0.00')
            customer['unallocated_credits'] = Decimal('0.00')
            customer['missing_due_dates'] = 0
            customer['missing_opening_balance_date'] = False
            customer['missing_date_details'] = []

            customer_lookup[customer['customer_id']] = customer

            if customer['customer_type'] == 'individual':
                customer['customer_name'] = (
                    f"{customer['first_name'] or ''} "
                    f"{customer['last_name'] or ''}"
                ).strip()
            else:
                customer['customer_name'] = (
                    customer['trading_name']
                    or customer['registered_name']
                    or 'Unnamed Customer'
                )

            opening_balance = Decimal(
                str(customer['opening_balance'] or 0)
            )

            if opening_balance > 0:

                opening_date = customer['opening_balance_date']

                if not opening_date:
                    opening_date = report_date
                    customer['missing_opening_balance_date'] = True

                    customer['missing_date_details'].append(
                        'Opening balance has no date. '
                        'Temporarily included in Current.'
                    )

                days_overdue = (report_date - opening_date).days

                if days_overdue <= 0:
                    bucket = 'current'
                elif days_overdue <= 30:
                    bucket = '30_days'
                elif days_overdue <= 60:
                    bucket = '60_days'
                elif days_overdue <= 90:
                    bucket = '90_days'
                else:
                    bucket = '120_plus'

                customer['age_buckets'][bucket] += opening_balance

            elif opening_balance < 0:

                customer['unallocated_credits'] += abs(
                    opening_balance
                )

        cursor.execute("""
            SELECT
                ct.customer_transaction_id,
                ct.customer_id,
                ct.transaction_number,
                ct.transaction_type,
                ct.transaction_date,
                ct.due_date,
                ct.debit_amount,

                COALESCE(
                    (
                        SELECT SUM(ca.allocated_amount)
                        FROM customer_allocations ca
                        WHERE ca.company_id = ct.company_id
                          AND ca.customer_id = ct.customer_id
                          AND ca.invoice_transaction_id =
                              ct.customer_transaction_id
                          AND ca.allocation_status = 'active'
                          AND ca.allocation_date <= %s
                    ),
                    0
                ) AS allocated_amount

            FROM customer_transactions ct

            WHERE ct.company_id = %s
              AND ct.transaction_type IN (
                  'invoice',
                  'debit_adjustment'
              )
              AND ct.transaction_status = 'posted'
              AND ct.transaction_date <= %s

            ORDER BY
                ct.transaction_date ASC,
                ct.customer_transaction_id ASC

        """, (report_date, company_id, report_date))

        invoice_records = cursor.fetchall()

        for invoice in invoice_records:

            customer = customer_lookup.get(
                invoice['customer_id']
            )

            if not customer:
                continue

            debit = Decimal(
                str(invoice['debit_amount'] or 0)
            )

            allocated = Decimal(
                str(invoice['allocated_amount'] or 0)
            )

            outstanding = max(
                debit - allocated,
                Decimal('0.00')
            )

            if outstanding <= 0:
                continue

            ageing_date = invoice['due_date']

            if not ageing_date:

                ageing_date = invoice['transaction_date']

                customer['missing_due_dates'] += 1

                customer['missing_date_details'].append(
                    f"{invoice['transaction_type'].replace('_', ' ').title()} "
                    f"{invoice['transaction_number'] or ''} "
                    f"has no due date. Transaction date used instead."
                )

            days_overdue = (report_date - ageing_date).days

            if days_overdue <= 0:
                bucket = 'current'
            elif days_overdue <= 30:
                bucket = '30_days'
            elif days_overdue <= 60:
                bucket = '60_days'
            elif days_overdue <= 90:
                bucket = '90_days'
            else:
                bucket = '120_plus'

            customer['age_buckets'][bucket] += outstanding

        cursor.execute("""
            SELECT
                ct.customer_id,
                ct.transaction_type,
                SUM(GREATEST(ct.credit_amount - COALESCE((
                    SELECT SUM(ca.allocated_amount)
                    FROM customer_allocations AS ca
                    WHERE ca.company_id = ct.company_id AND ca.customer_id = ct.customer_id
                      AND ca.payment_transaction_id = ct.customer_transaction_id
                      AND ca.allocation_status = 'active' AND ca.allocation_date <= %s
                ), 0), 0)) AS total_amount

            FROM customer_transactions AS ct

            WHERE company_id = %s
              AND transaction_status = 'posted'
              AND transaction_date <= %s
              AND transaction_type IN (
                  'receipt',
                  'credit_note',
                  'credit_adjustment'
              )

            GROUP BY
                customer_id,
                transaction_type

        """, (report_date, company_id, report_date))

        credit_records = cursor.fetchall()

        for record in credit_records:

            customer = customer_lookup.get(
                record['customer_id']
            )

            if not customer:
                continue

            amount = Decimal(
                str(record['total_amount'] or 0)
            )

            if record['transaction_type'] == 'receipt':

                customer['unallocated_receipts'] += amount

            else:

                customer['unallocated_credits'] += amount

        overall_totals = {
            'current': Decimal('0.00'),
            '30_days': Decimal('0.00'),
            '60_days': Decimal('0.00'),
            '90_days': Decimal('0.00'),
            '120_plus': Decimal('0.00'),
            'total_outstanding': Decimal('0.00'),
            'unallocated_receipts': Decimal('0.00'),
            'unallocated_credits': Decimal('0.00')
        }

        for customer in customers_list:

            for bucket in customer['age_buckets']:

                overall_totals[bucket] += (
                    customer['age_buckets'][bucket]
                )

            customer['total_outstanding'] = sum(
                customer['age_buckets'].values(),
                Decimal('0.00')
            )

            overall_totals['total_outstanding'] += (
                customer['total_outstanding']
            )

            overall_totals['unallocated_receipts'] += (
                customer['unallocated_receipts']
            )

            overall_totals['unallocated_credits'] += (
                customer['unallocated_credits']
            )

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        return render_template(
            'customer_age_analysis.html',
            customers=customers_list,
            company_name=company_name,
            report_date=report_date,
            overall_totals=overall_totals
        )

    except Error as e:
        print('Customer age analysis database error:', e)
        flash('Unable to generate customer age analysis.', 'error')
        return redirect(url_for('customers'))

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

@app.route('/business-owner/customers/<int:customer_id>/receipts/new', methods=['GET', 'POST'])
def record_customer_receipt(customer_id):
    from secrets import compare_digest, token_urlsafe

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    receipt_url = url_for('record_customer_receipt', customer_id=customer_id)
    posting = request.method == 'POST'
    if posting:
        expected = session.get('customer_receipt_csrf', '')
        token = request.form.get('csrf_token', '')
        if not expected or not compare_digest(expected.encode(), token.encode()):
            flash('Refresh the receipt page and try again.', 'error')
            return redirect(receipt_url)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        if posting:
            connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)
        user_id = session['user_id']
        company = get_active_business_company(cursor, user_id)
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        company_id = company['company_id']

        if posting and not lock_accounting_company(cursor, company_id):
            flash('Business account not found.', 'error')
            return redirect(url_for('customers'))

        cursor.execute(
            """
            SELECT customer_code, customer_status, control_account_id,
                   COALESCE(NULLIF(trading_name, ''), NULLIF(registered_name, ''),
                            CONCAT_WS(' ', first_name, last_name)) AS customer_name
            FROM customers WHERE customer_id = %s AND company_id = %s
            """ + (' FOR UPDATE' if posting else ''),
            (customer_id, company_id)
        )
        customer = cursor.fetchone()
        if not customer or customer['customer_status'] != 'active':
            flash('Choose an active customer to record a receipt.', 'error')
            return redirect(url_for('customers'))

        cursor.execute(
            """
            SELECT b.bank_account_id, b.bank_name, RIGHT(b.account_number, 4) AS account_suffix,
                   a.account_code, a.account_name, a.account_id
            FROM company_bank_accounts AS b
            INNER JOIN accounts AS a
                ON a.company_id = b.company_id AND a.account_id = b.ledger_account_id
            WHERE b.company_id = %s AND b.account_status = 'active'
              AND a.account_status = 'active' AND a.account_type = 'Asset'
              AND a.account_id <> %s
            ORDER BY b.bank_name, b.bank_account_id
            """ + (' FOR UPDATE' if posting else ''),
            (company_id, customer['control_account_id'])
        )
        banks = cursor.fetchall()
        if not posting:
            if 'customer_receipt_csrf' not in session:
                session['customer_receipt_csrf'] = token_urlsafe(32)
            return render_template(
                'record_customer_receipt.html', customer=customer, customer_id=customer_id,
                banks=banks, today=date.today().isoformat(), csrf_token=session['customer_receipt_csrf']
            )

        bank_id = request.form.get('bank_account_id', type=int)
        bank = next((row for row in banks if row['bank_account_id'] == bank_id), None)
        if not bank:
            raise ValueError('Choose an active bank account linked to the General Ledger.')
        date_text = request.form.get('receipt_date', '')
        try:
            receipt_date = date.fromisoformat(date_text)
            if date_text != receipt_date.isoformat() or receipt_date.year < 1000:
                raise ValueError
        except ValueError:
            raise ValueError('Enter a valid receipt date.') from None
        amount_text = request.form.get('amount', '').strip()
        if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', amount_text):
            raise ValueError('Enter a positive receipt amount with up to two decimal places.')
        amount = Decimal(amount_text)
        if amount <= 0:
            raise ValueError('Enter a positive receipt amount.')
        reference = request.form.get('reference_number', '').strip()
        if not reference or len(reference) > 100:
            raise ValueError('Enter a payment reference of up to 100 characters.')

        number = post_customer_receipt(
            cursor, company_id, user_id, customer_id, customer['control_account_id'],
            bank['account_id'], receipt_date, amount, reference
        )
        connection.commit()
        flash(f'Receipt {number} posted. Select it below to allocate it to an invoice.', 'success')
        return redirect(url_for('allocate_customer_payment', customer_id=customer_id))
    except ValueError as error:
        flash(str(error), 'error')
        return redirect(receipt_url)
    except Error:
        app.logger.exception('Customer receipt operation failed')
        flash('Unable to record the customer receipt.', 'error')
        return redirect(url_for('view_customer', customer_id=customer_id))
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()


def post_customer_receipt(cursor, company_id, user_id, customer_id, control_id,
                          bank_ledger_id, receipt_date, amount, reference):
    if accounting_period_is_locked(cursor, company_id, receipt_date):
        raise ValueError('This accounting period is locked. The receipt was not posted.')

    cursor.execute(
        """
        SELECT account_id FROM accounts
        WHERE company_id = %s AND account_id = %s
          AND account_status = 'active' AND account_type = 'Asset'
        FOR UPDATE
        """,
        (company_id, control_id)
    )
    if not cursor.fetchone():
        raise ValueError('The customer needs an active receivables control account.')

    cursor.execute(
        """
        SELECT transaction_number FROM customer_transactions
        WHERE company_id = %s AND customer_id = %s
          AND transaction_type = 'receipt' AND transaction_status = 'posted'
          AND reference_number = %s
        LIMIT 1
        """,
        (company_id, customer_id, reference)
    )
    existing = cursor.fetchone()
    if existing:
        raise ValueError(f"A receipt already uses this reference: {existing['transaction_number']}.")

    prefix = f'JRN-{receipt_date.year}-'
    cursor.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
               + 1 AS next_number
        FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
        """,
        (company_id, f'{prefix}%')
    )
    sequence = int(cursor.fetchone()['next_number'])
    journal_number = f'{prefix}{sequence:06d}'
    receipt_number = f'RCT-{receipt_date.year}-{sequence:06d}'
    description = f'Customer receipt {receipt_number}'
    cursor.execute(
        """
        INSERT INTO journal_entries (
            company_id, entry_number, reference_number, entry_date,
            description, entry_status, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, journal_number, reference, receipt_date, description, user_id)
    )
    journal_id = cursor.lastrowid
    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        [
            (journal_id, bank_ledger_id, description, amount, 0),
            (journal_id, control_id, description, 0, amount),
        ]
    )
    cursor.execute(
        """
        INSERT INTO customer_transactions (
            company_id, customer_id, transaction_number, transaction_type,
            transaction_date, reference_number, description,
            debit_amount, credit_amount, transaction_status, journal_entry_id, created_by_user_id
        ) VALUES (%s, %s, %s, 'receipt', %s, %s, %s, 0, %s, 'posted', %s, %s)
        """,
        (company_id, customer_id, receipt_number, receipt_date, reference,
         description, amount, journal_id, user_id)
    )
    cursor.execute(
        """
        INSERT INTO audit_logs (user_id, company_id, action, description)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, company_id, 'customer_receipt_posted',
         f'Receipt {receipt_number} posted as {journal_number}.')
    )
    return receipt_number


# <Allocate Customer Payments>

@app.route(
    '/business-owner/customers/<int:customer_id>/allocate-payment',
    methods=['GET', 'POST']
)
def allocate_customer_payment(customer_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash('You do not have permission to access this page.', 'error')
        return redirect(url_for('login'))

    from secrets import compare_digest, token_urlsafe

    if request.method == 'POST':
        token = request.form.get('csrf_token', '')
        expected = session.get('payment_allocation_csrf', '')
        if not expected or not compare_digest(expected.encode(), token.encode()):
            flash('Refresh the allocation page and try again.', 'error')
            return redirect(url_for('allocate_customer_payment', customer_id=customer_id))
    elif 'payment_allocation_csrf' not in session:
        session['payment_allocation_csrf'] = token_urlsafe(32)

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        if request.method == 'POST':
            connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)

        current_company = get_active_business_company(
            cursor, session['user_id']
        )

        if not current_company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))

        company_id = current_company['company_id']
        if request.method == 'POST' and not lock_accounting_company(cursor, company_id):
            return redirect(url_for('business_owner_dashboard'))


        cursor.execute("""
            SELECT *
            FROM customers
            WHERE customer_id = %s
              AND company_id = %s
            LIMIT 1
        """, (customer_id, company_id))

        customer = cursor.fetchone()

        if not customer:
            flash('Customer record was not found.', 'error')
            return redirect(url_for('customers'))

        # SAVE PAYMENT ALLOCATION

        if request.method == 'POST':

            submission_key = request.form.get('submission_key', '')
            if not re.fullmatch(r'[A-Za-z0-9_-]{43}', submission_key):
                flash('Refresh the allocation page and try again.', 'error')
                return redirect(url_for('allocate_customer_payment', customer_id=customer_id))
            cursor.execute(
                'SELECT allocation_id FROM customer_allocations WHERE company_id = %s AND submission_key = %s',
                (company_id, submission_key)
            )
            if cursor.fetchone():
                flash('This payment allocation has already been saved.', 'success')
                return redirect(url_for('allocate_customer_payment', customer_id=customer_id))


            try:
                payment_transaction_id = int(
                    request.form.get('payment_transaction_id', '')
                )

                invoice_transaction_id = int(
                    request.form.get('invoice_transaction_id', '')
                )

                allocated_amount = Decimal(
                    request.form.get('allocated_amount', '')
                )

                allocation_date = datetime.strptime(
                    request.form.get('allocation_date', ''),
                    '%Y-%m-%d'
                ).date()

            except (ValueError, InvalidOperation):
                flash('Please enter valid allocation details.', 'error')
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            if not allocated_amount.is_finite() or not Decimal('0.00') < allocated_amount <= Decimal('9999999999999.99'):
                flash('The allocation amount must be greater than zero.', 'error')
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            if allocated_amount != allocated_amount.quantize(Decimal('0.01')):
                flash('The allocation amount cannot have more than two decimal places.', 'error')
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            # Lock and validate the receipt transaction

            cursor.execute("""
                SELECT *
                FROM customer_transactions
                WHERE customer_transaction_id = %s
                  AND company_id = %s
                  AND customer_id = %s
                FOR UPDATE
            """, (
                payment_transaction_id,
                company_id,
                customer_id
            ))

            receipt = cursor.fetchone()

            if not receipt:
                connection.rollback()
                flash('The selected receipt could not be found.', 'error')
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            if (
                receipt['transaction_type'] != 'receipt'
                or receipt['transaction_status'] != 'posted'
            ):
                connection.rollback()
                flash('Only posted customer receipts can be allocated.', 'error')
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            # Lock and validate the invoice transaction

            cursor.execute("""
                SELECT *
                FROM customer_transactions
                WHERE customer_transaction_id = %s
                  AND company_id = %s
                  AND customer_id = %s
                FOR UPDATE
            """, (
                invoice_transaction_id,
                company_id,
                customer_id
            ))

            invoice = cursor.fetchone()

            if not invoice:
                connection.rollback()
                flash('The selected invoice could not be found.', 'error')
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            if (
                invoice['transaction_type'] != 'invoice'
                or invoice['transaction_status'] != 'posted'
            ):
                connection.rollback()
                flash('Only posted customer invoices can receive allocations.', 'error')
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            if allocation_date < max(receipt['transaction_date'], invoice['transaction_date']):
                connection.rollback()
                flash('The allocation date cannot be before the receipt or invoice date.', 'error')
                return redirect(url_for('allocate_customer_payment', customer_id=customer_id))

            # Calculate receipt allocations already saved

            cursor.execute("""
                SELECT COALESCE(SUM(allocated_amount), 0)
                    AS total_allocated
                FROM customer_allocations
                WHERE company_id = %s
                  AND customer_id = %s
                  AND payment_transaction_id = %s
                  AND allocation_status = 'active'
            """, (
                company_id,
                customer_id,
                payment_transaction_id
            ))

            receipt_allocation_result = cursor.fetchone()

            receipt_already_allocated = Decimal(
                str(receipt_allocation_result['total_allocated'] or 0)
            )

            receipt_available = (
                Decimal(str(receipt['credit_amount'] or 0))
                - receipt_already_allocated
            )

            # Calculate invoice allocations already saved

            cursor.execute("""
                SELECT COALESCE(SUM(allocated_amount), 0)
                    AS total_allocated
                FROM customer_allocations
                WHERE company_id = %s
                  AND customer_id = %s
                  AND invoice_transaction_id = %s
                  AND allocation_status = 'active'
            """, (
                company_id,
                customer_id,
                invoice_transaction_id
            ))

            invoice_allocation_result = cursor.fetchone()

            invoice_already_allocated = Decimal(
                str(invoice_allocation_result['total_allocated'] or 0)
            )

            invoice_outstanding = (
                Decimal(str(invoice['debit_amount'] or 0))
                - invoice_already_allocated
            )

            # Validate allocation amount

            if allocated_amount > receipt_available:
                connection.rollback()
                flash(
                    'The allocation amount exceeds the receipt available balance.',
                    'error'
                )
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            if allocated_amount > invoice_outstanding:
                connection.rollback()
                flash(
                    'The allocation amount exceeds the invoice outstanding balance.',
                    'error'
                )
                return redirect(
                    url_for(
                        'allocate_customer_payment',
                        customer_id=customer_id
                    )
                )

            recognise_customer_allocation_vat(
                cursor, company_id, session['user_id'], receipt, invoice, allocated_amount
            )

            # Save allocation

            cursor.execute("""
                INSERT INTO customer_allocations (
                    company_id,
                    customer_id,
                    payment_transaction_id,
                    invoice_transaction_id,
                    allocated_amount,
                    allocation_date,
                    allocation_status,
                    created_by_user_id,
                    submission_key
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'active', %s, %s)
            """, (
                company_id,
                customer_id,
                payment_transaction_id,
                invoice_transaction_id,
                allocated_amount,
                allocation_date,
                session['user_id'],
                submission_key
            ))

            connection.commit()

            flash('Customer payment allocation saved successfully.', 'success')

            return redirect(
                url_for(
                    'allocate_customer_payment',
                    customer_id=customer_id
                )
            )

        # LOAD OUTSTANDING INVOICES

        cursor.execute("""
            SELECT
                ct.customer_transaction_id,
                ct.transaction_number,
                ct.transaction_date,
                ct.due_date,
                ct.reference_number,
                ct.description,
                ct.debit_amount,

                COALESCE(
                    (
                        SELECT SUM(ca.allocated_amount)
                        FROM customer_allocations ca
                        WHERE ca.company_id = ct.company_id
                          AND ca.customer_id = ct.customer_id
                          AND ca.invoice_transaction_id =
                              ct.customer_transaction_id
                          AND ca.allocation_status = 'active'
                    ), 0
                ) AS allocated_amount

            FROM customer_transactions ct

            WHERE ct.company_id = %s
              AND ct.customer_id = %s
              AND ct.transaction_type = 'invoice'
              AND ct.transaction_status = 'posted'

            ORDER BY ct.transaction_date ASC,
                     ct.customer_transaction_id ASC
        """, (company_id, customer_id))

        invoices = cursor.fetchall()

        for invoice in invoices:
            invoice['outstanding_amount'] = (
                Decimal(str(invoice['debit_amount'] or 0))
                - Decimal(str(invoice['allocated_amount'] or 0))
            )

        # LOAD AVAILABLE RECEIPTS

        cursor.execute("""
            SELECT
                ct.customer_transaction_id,
                ct.transaction_number,
                ct.transaction_date,
                ct.reference_number,
                ct.description,
                ct.credit_amount,

                COALESCE(
                    (
                        SELECT SUM(ca.allocated_amount)
                        FROM customer_allocations ca
                        WHERE ca.company_id = ct.company_id
                          AND ca.customer_id = ct.customer_id
                          AND ca.payment_transaction_id =
                              ct.customer_transaction_id
                          AND ca.allocation_status = 'active'
                    ), 0
                ) AS allocated_amount

            FROM customer_transactions ct

            WHERE ct.company_id = %s
              AND ct.customer_id = %s
              AND ct.transaction_type = 'receipt'
              AND ct.transaction_status = 'posted'

            ORDER BY ct.transaction_date ASC,
                     ct.customer_transaction_id ASC
        """, (company_id, customer_id))

        receipts = cursor.fetchall()

        for receipt in receipts:
            receipt['available_amount'] = (
                Decimal(str(receipt['credit_amount'] or 0))
                - Decimal(str(receipt['allocated_amount'] or 0))
            )

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        return render_template(
            'allocate_customer_payment.html',
            customer=customer,
            invoices=invoices,
            receipts=receipts,
            company_name=company_name,
            today=date.today().isoformat(),
            submission_key=token_urlsafe(32)
        )

    except ValueError as error:
        if connection:
            connection.rollback()
        flash(str(error), 'error')
        return redirect(url_for('allocate_customer_payment', customer_id=customer_id))

    except Error as e:

        if connection:
            connection.rollback()

        print('Customer payment allocation database error:', e)

        flash('Unable to process customer payment allocation.', 'error')

        return redirect(
            url_for(
                'view_customer',
                customer_id=customer_id
            )
        )

    finally:

        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

def recognise_customer_allocation_vat(cursor, company_id, user_id, receipt, invoice, amount):
    cursor.execute(
        """
        SELECT vat_amount FROM sales_invoices
        WHERE company_id = %s AND customer_transaction_id = %s AND invoice_status = 'posted'
        """,
        (company_id, invoice['customer_transaction_id'])
    )
    document = cursor.fetchone()
    if not document or not document['vat_amount']:
        return

    payment_date = receipt['transaction_date']
    recognition = prepare_cash_vat(
        cursor, company_id, invoice['journal_entry_id'], payment_date, 'output',
        invoice['debit_amount'], document['vat_amount'], amount
    )
    if recognition is None:
        return
    if payment_date < invoice['transaction_date']:
        raise ValueError('Payments-basis VAT on a receipt dated before its invoice requires manual review.')
    if accounting_period_is_locked(cursor, company_id, payment_date):
        raise ValueError('The receipt month is locked. Reopen it before allocating this VAT receipt.')

    debit, credit, vat = recognition
    journal_id = None
    if vat:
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
        description = f"Output VAT on receipt {receipt['transaction_number']} for {invoice['transaction_number']}"
        cursor.execute(
            """
            INSERT INTO journal_entries (
                company_id, entry_number, reference_number, entry_date,
                description, entry_status, created_by_user_id
            ) VALUES (%s, %s, %s, %s, %s, 'posted', %s)
            """,
            (company_id, number, receipt['transaction_number'], payment_date, description, user_id)
        )
        journal_id = cursor.lastrowid
        cursor.executemany(
            """
            INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
            VALUES (%s, %s, %s, %s, %s)
            """,
            [(journal_id, debit, description, vat, 0), (journal_id, credit, description, 0, vat)]
        )
        cursor.execute(
            """
            INSERT INTO audit_logs (user_id, company_id, action, description)
            VALUES (%s, %s, %s, %s)
            """,
            (user_id, company_id, 'customer_receipt_vat_recognised', f'{description} posted as {number}.')
        )

    remember_cash_vat(
        cursor, company_id, invoice['journal_entry_id'], receipt['journal_entry_id'],
        journal_id, amount, vat
    )


@app.route('/business-owner/suppliers', methods=['GET', 'POST'])
def supplier_accounts():
    from secrets import compare_digest, token_urlsafe

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    posting = request.method == 'POST'
    action = request.form.get('action') if posting else None
    page_url = url_for('supplier_accounts', _anchor='purchases' if action == 'post_bill' else 'suppliers')
    if posting:
        expected = session.get('supplier_csrf', '')
        token = request.form.get('csrf_token', '')
        if not expected or not compare_digest(expected.encode(), token.encode()):
            flash('Refresh the supplier page and try again.', 'error')
            return redirect(page_url)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        if posting:
            connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)
        user_id = session['user_id']
        company = get_active_business_company(cursor, user_id)
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        company_id = company['company_id']

        if posting:
            if not lock_accounting_company(cursor, company_id):
                flash('Business account not found.', 'error')
                return redirect(url_for('business_owner_dashboard'))

            if action == 'add_supplier':
                name = request.form.get('supplier_name', '').strip()
                email = request.form.get('email', '').strip()
                phone = request.form.get('phone', '').strip()
                if not name or len(name) > 150 or len(email) > 150 or len(phone) > 40:
                    raise ValueError('Enter a supplier name and check the contact fields.')
                cursor.execute(
                    'SELECT supplier_id FROM suppliers WHERE company_id = %s AND supplier_name = %s',
                    (company_id, name)
                )
                if cursor.fetchone():
                    raise ValueError('A supplier with this name already exists.')
                cursor.execute(
                    """
                    INSERT INTO suppliers (company_id, supplier_name, email, phone)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (company_id, name, email or None, phone or None)
                )
                message = 'Supplier added.'
            elif action == 'post_bill':
                journal_number = post_supplier_bill(cursor, company_id, user_id, request.form)
                message = f'Supplier bill posted as {journal_number}.'
            else:
                raise ValueError('Choose a supplier action.')

            connection.commit()
            flash(message, 'success')
            return redirect(page_url)

        cursor.execute(
            """
            SELECT s.supplier_id, s.supplier_name, s.supplier_status, s.email, s.phone,
                   COALESCE(b.total_billed, 0) AS total_billed
            FROM suppliers AS s
            LEFT JOIN (
                SELECT supplier_id, SUM(amount) AS total_billed
                FROM supplier_bills WHERE company_id = %s GROUP BY supplier_id
            ) AS b ON b.supplier_id = s.supplier_id
            WHERE s.company_id = %s ORDER BY s.supplier_name
            """,
            (company_id, company_id)
        )
        suppliers = cursor.fetchall()
        cursor.execute(
            """
            SELECT account_id, account_code, account_name FROM accounts
            WHERE company_id = %s AND account_status = 'active' AND account_type = 'Expense'
            ORDER BY account_code
            """,
            (company_id,)
        )
        expense_accounts = cursor.fetchall()
        cursor.execute(
            """
            SELECT b.supplier_bill_id, b.invoice_reference, b.bill_date, b.due_date,
                   b.amount, b.vat_amount, b.journal_entry_id, s.supplier_name, b.description,
                   b.amount - COALESCE((
                       SELECT SUM(p.amount) FROM supplier_payments AS p
                       WHERE p.company_id = b.company_id AND p.supplier_bill_id = b.supplier_bill_id
                   ), 0) - COALESCE((
                       SELECT SUM(sc.amount) FROM supplier_credit_notes AS sc
                       WHERE sc.company_id = b.company_id AND sc.supplier_bill_id = b.supplier_bill_id
                   ), 0) AS outstanding
            FROM supplier_bills AS b
            INNER JOIN suppliers AS s
                ON s.company_id = b.company_id AND s.supplier_id = b.supplier_id
            WHERE b.company_id = %s
            ORDER BY b.bill_date DESC, b.supplier_bill_id DESC
            """,
            (company_id,)
        )
        if 'supplier_csrf' not in session:
            session['supplier_csrf'] = token_urlsafe(32)
        return render_template(
            'supplier_accounts.html', suppliers=suppliers, bills=cursor.fetchall(),
            expense_accounts=expense_accounts, csrf_token=session['supplier_csrf'],
            today=date.today().isoformat()
        )
    except ValueError as error:
        flash(str(error), 'error')
        return redirect(page_url)
    except Error:
        app.logger.exception('Supplier account operation failed')
        flash('Unable to open or update Supplier Accounts.', 'error')
        return redirect(url_for('business_owner_dashboard'))
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()


@app.route('/business-owner/suppliers/ageing')
@app.route('/business-owner/suppliers/<int:supplier_id>/statement')
def supplier_reports(supplier_id=None):
    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    as_of = date.today()
    date_text = request.args.get('as_of')
    if date_text:
        try:
            as_of = date.fromisoformat(date_text)
            if date_text != as_of.isoformat() or as_of.year < 1000:
                raise ValueError
        except ValueError:
            flash('Enter a valid report date.', 'error')
            return redirect(url_for('supplier_reports', supplier_id=supplier_id))

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        company = get_active_business_company(cursor, session['user_id'])
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        company_id = company['company_id']
        cursor.execute(
            """
            SELECT supplier_id, supplier_name FROM suppliers
            WHERE company_id = %s
            """ + (' AND supplier_id = %s' if supplier_id is not None else '') +
            ' ORDER BY supplier_name, supplier_id',
            (company_id, supplier_id) if supplier_id is not None else (company_id,)
        )
        suppliers = cursor.fetchall()
        if supplier_id is not None and not suppliers:
            flash('Supplier not found for this company.', 'error')
            return redirect(url_for('supplier_accounts'))

        cursor.execute(
            """
            WITH bills AS (
                SELECT supplier_id, supplier_bill_id, bill_date, due_date,
                       invoice_reference, description, amount, journal_entry_id
                FROM supplier_bills
                WHERE company_id = %s AND bill_date <= %s
                  AND (%s IS NULL OR supplier_id = %s)
            )
            SELECT supplier_id, supplier_bill_id, bill_date AS activity_date, due_date,
                   invoice_reference AS reference, description, amount, journal_entry_id, 0 AS kind
            FROM bills
            UNION ALL
            SELECT b.supplier_id, b.supplier_bill_id, p.payment_date, NULL,
                   p.payment_reference, CONCAT('Payment for ', b.invoice_reference),
                   p.amount, p.journal_entry_id, 1
            FROM bills AS b
            INNER JOIN supplier_payments AS p
                ON p.company_id = %s AND p.supplier_bill_id = b.supplier_bill_id
            WHERE p.payment_date <= %s
            UNION ALL
            SELECT b.supplier_id, b.supplier_bill_id, sc.credit_date, NULL,
                   sc.credit_reference, sc.reason, sc.amount, sc.journal_entry_id, 2
            FROM bills AS b
            INNER JOIN supplier_credit_notes AS sc
                ON sc.company_id = %s AND sc.supplier_bill_id = b.supplier_bill_id
            WHERE sc.credit_date <= %s
            ORDER BY activity_date, kind, journal_entry_id
            """,
            (company_id, as_of, supplier_id, supplier_id, company_id, as_of, company_id, as_of)
        )
        activities = cursor.fetchall()
        ageing, totals = build_supplier_ageing(suppliers, activities, as_of)
        zero = Decimal('0.00')
        closing = zero
        if supplier_id is not None:
            for activity in activities:
                activity['increase'] = activity['amount'] if activity['kind'] == 0 else zero
                activity['decrease'] = zero if activity['kind'] == 0 else activity['amount']
                closing += activity['increase'] - activity['decrease']
                activity['balance'] = closing

        return render_template(
            'supplier_reports.html', company=company, as_of=as_of, supplier_id=supplier_id,
            supplier=suppliers[0] if supplier_id is not None else None, activities=activities,
            closing=closing, ageing=ageing, totals=totals
        )
    except Error:
        app.logger.exception('Supplier report failed')
        flash('Unable to generate the supplier report.', 'error')
        return redirect(url_for('supplier_accounts'))
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()


def build_supplier_ageing(suppliers, activities, as_of):
    zero = Decimal('0.00')
    bills = {}
    applied = {}
    for activity in activities:
        bill_id = activity['supplier_bill_id']
        if activity['kind'] == 0:
            bills[bill_id] = activity
        else:
            applied[bill_id] = applied.get(bill_id, zero) + activity['amount']

    ageing = {supplier['supplier_id']: dict(supplier, buckets=[zero] * 5, total=zero)
              for supplier in suppliers}
    totals = [zero] * 5
    for bill_id, bill in bills.items():
        outstanding = bill['amount'] - applied.get(bill_id, zero)
        days = (as_of - (bill['due_date'] or bill['activity_date'])).days
        bucket = sum(days > cutoff for cutoff in (0, 30, 60, 90))
        supplier = ageing[bill['supplier_id']]
        supplier['buckets'][bucket] += outstanding
        supplier['total'] += outstanding
        totals[bucket] += outstanding

    return list(ageing.values()), totals


@app.route('/business-owner/suppliers/bills/<int:bill_id>/payment', methods=['GET', 'POST'])
def record_supplier_payment(bill_id):
    from secrets import compare_digest, token_urlsafe

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    posting = request.method == 'POST'
    payment_url = url_for('record_supplier_payment', bill_id=bill_id)
    is_credit = posting and request.form.get('action') == 'credit'
    if posting:
        expected = session.get('supplier_csrf', '')
        token = request.form.get('csrf_token', '')
        if not expected or not compare_digest(expected.encode(), token.encode()):
            flash('Refresh the payment page and try again.', 'error')
            return redirect(payment_url)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        if posting:
            connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)
        user_id = session['user_id']
        company = get_active_business_company(cursor, user_id)
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        company_id = company['company_id']
        if posting and not lock_accounting_company(cursor, company_id):
            return redirect(url_for('supplier_accounts'))

        cursor.execute(
            """
            SELECT b.supplier_bill_id, b.supplier_id, b.invoice_reference, b.bill_date, b.amount, b.vat_amount,
                   b.journal_entry_id, s.supplier_name
            FROM supplier_bills AS b
            INNER JOIN suppliers AS s ON s.company_id = b.company_id AND s.supplier_id = b.supplier_id
            WHERE b.company_id = %s AND b.supplier_bill_id = %s
            """ + (' FOR UPDATE' if posting else ''),
            (company_id, bill_id)
        )
        bill = cursor.fetchone()
        if not bill:
            flash('Supplier bill not found for this company.', 'error')
            return redirect(url_for('supplier_accounts'))

        cursor.execute(
            """
            SELECT payment_date, payment_reference, amount, journal_entry_id
            FROM supplier_payments WHERE company_id = %s AND supplier_bill_id = %s
            ORDER BY payment_date, supplier_payment_id
            """,
            (company_id, bill_id)
        )
        payments = cursor.fetchall()
        cursor.execute(
            """
            SELECT credit_date, credit_reference, reason, amount, vat_amount, journal_entry_id
            FROM supplier_credit_notes WHERE company_id = %s AND supplier_bill_id = %s
            ORDER BY credit_date, supplier_credit_note_id
            """,
            (company_id, bill_id)
        )
        credits = cursor.fetchall()
        outstanding = bill['amount'] - sum(
            (entry['amount'] for entry in payments + credits), Decimal('0.00')
        )

        if is_credit:
            date_text = request.form.get('credit_date', '')
            try:
                credit_date = date.fromisoformat(date_text)
                if date_text != credit_date.isoformat() or credit_date < bill['bill_date']:
                    raise ValueError
            except ValueError:
                raise ValueError('Enter a credit date on or after the bill date.') from None

            amount_text = request.form.get('amount', '').strip()
            if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', amount_text):
                raise ValueError('Enter a credit amount with up to two decimal places.')
            amount = Decimal(amount_text)
            if not 0 < amount <= outstanding:
                raise ValueError('Enter a positive credit no larger than the outstanding balance.')

            reference = request.form.get('credit_reference', '').strip()
            reason = request.form.get('reason', '').strip()
            if not reference or len(reference) > 100 or not reason or len(reason) > 120:
                raise ValueError('Enter a credit reference of up to 100 characters and a reason of up to 120 characters.')

            vat = read_supplier_input_vat(request.form, amount)
            credited_vat = sum((credit['vat_amount'] for credit in credits), Decimal('0.00'))
            credited_net = sum((credit['amount'] - credit['vat_amount'] for credit in credits), Decimal('0.00'))
            if vat > bill['vat_amount'] - credited_vat:
                raise ValueError('Credit VAT exceeds the input VAT remaining on the original bill.')
            if amount - vat > bill['amount'] - bill['vat_amount'] - credited_net:
                raise ValueError('The credit excluding VAT exceeds the original bill’s remaining net amount.')
            journal_number = post_supplier_credit_note(
                cursor, company_id, user_id, bill, credit_date, amount, reference, reason, vat
            )
            connection.commit()
            flash(f'Credit note posted as {journal_number} and applied to the bill.', 'success')
            return redirect(payment_url)

        cursor.execute(
            """
            SELECT b.bank_account_id, b.bank_name, RIGHT(b.account_number, 4) AS account_suffix,
                   a.account_id, a.account_code
            FROM company_bank_accounts AS b
            INNER JOIN accounts AS a
                ON a.company_id = b.company_id AND a.account_id = b.ledger_account_id
            WHERE b.company_id = %s AND b.account_status = 'active'
              AND a.account_status = 'active' AND a.account_type = 'Asset'
            ORDER BY b.bank_name, b.bank_account_id
            """ + (' FOR UPDATE' if posting else ''),
            (company_id,)
        )
        banks = cursor.fetchall()
        if not posting:
            if 'supplier_csrf' not in session:
                session['supplier_csrf'] = token_urlsafe(32)
            return render_template(
                'record_supplier_payment.html', bill=bill, outstanding=outstanding, payments=payments, credits=credits,
                banks=banks, payment_date=max(date.today(), bill['bill_date']).isoformat(),
                csrf_token=session['supplier_csrf']
            )

        bank_id = request.form.get('bank_account_id', type=int)
        bank = next((row for row in banks if row['bank_account_id'] == bank_id), None)
        if not bank:
            raise ValueError('Select an active bank account linked to the General Ledger.')

        date_text = request.form.get('payment_date', '')
        try:
            payment_date = date.fromisoformat(date_text)
            if date_text != payment_date.isoformat() or payment_date < bill['bill_date']:
                raise ValueError
        except ValueError:
            raise ValueError('Enter a payment date on or after the bill date.') from None

        amount_text = request.form.get('amount', '').strip()
        if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', amount_text):
            raise ValueError('Enter a payment amount with up to two decimal places.')
        amount = Decimal(amount_text)
        if not 0 < amount <= outstanding:
            raise ValueError('Enter a positive payment no larger than the outstanding balance.')

        reference = request.form.get('payment_reference', '').strip()
        if not reference or len(reference) > 100:
            raise ValueError('Enter a payment reference of up to 100 characters.')
        journal_number = post_supplier_payment(
            cursor, company_id, user_id, bill, bank, payment_date, amount, reference
        )
        connection.commit()
        flash(f'Payment posted as {journal_number} and applied to the bill.', 'success')
        return redirect(payment_url)
    except ValueError as error:
        flash(str(error), 'error')
        return redirect(payment_url)
    except Error:
        app.logger.exception('Supplier bill settlement operation failed')
        flash('Unable to update the supplier bill.', 'error')
        return redirect(url_for('supplier_accounts'))
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()


def post_supplier_credit_note(cursor, company_id, user_id, bill, credit_date, amount, reference, reason, vat):
    if accounting_period_is_locked(cursor, company_id, credit_date):
        raise ValueError('This accounting period is locked. The credit note was not posted.')
    if vat:
        check_invoice_basis_vat(cursor, company_id, credit_date)

    cursor.execute(
        """
        SELECT sc.supplier_credit_note_id
        FROM supplier_credit_notes AS sc
        INNER JOIN supplier_bills AS b
            ON b.company_id = sc.company_id AND b.supplier_bill_id = sc.supplier_bill_id
        WHERE sc.company_id = %s AND b.supplier_id = %s AND sc.credit_reference = %s
        LIMIT 1
        """,
        (company_id, bill['supplier_id'], reference)
    )
    if cursor.fetchone():
        raise ValueError('This supplier credit reference has already been posted.')

    cursor.execute(
        """
        SELECT jl.account_id, jl.debit, jl.credit, a.account_code, a.account_type, a.account_status
        FROM journal_entries AS je
        INNER JOIN journal_lines AS jl ON jl.journal_entry_id = je.journal_entry_id
        INNER JOIN accounts AS a ON a.account_id = jl.account_id AND a.company_id = je.company_id
        WHERE je.company_id = %s AND je.journal_entry_id = %s AND je.entry_status = 'posted'
        FOR UPDATE
        """,
        (company_id, bill['journal_entry_id'])
    )
    lines = cursor.fetchall()
    original_amount = bill['amount']
    original_vat = bill['vat_amount']
    expense = next((line for line in lines if line['account_type'] == 'Expense'
                    and line['debit'] == original_amount - original_vat and line['credit'] == 0), None)
    payable = next((line for line in lines if line['account_type'] == 'Liability'
                    and line['credit'] == original_amount and line['debit'] == 0), None)
    input_vat = next((line for line in lines if line['account_type'] == 'Asset'
                      and line['account_code'] == '1300'
                      and line['debit'] == original_vat and line['credit'] == 0), None)
    if (len(lines) != (3 if original_vat else 2) or not expense or not payable
            or (original_vat and not input_vat)
            or any(line['account_status'] != 'active' for line in lines)):
        raise ValueError('The original bill needs valid postings to active expense, payable and applicable VAT accounts.')

    prefix = f'JRN-{credit_date.year}-'
    cursor.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
               + 1 AS next_number
        FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
        """,
        (company_id, f'{prefix}%')
    )
    journal_number = f"{prefix}{int(cursor.fetchone()['next_number']):06d}"
    description = f"Supplier credit for bill {bill['invoice_reference']}: {reason}"
    cursor.execute(
        """
        INSERT INTO journal_entries (
            company_id, entry_number, reference_number, entry_date, description,
            entry_status, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, journal_number, reference, credit_date, description, user_id)
    )
    journal_id = cursor.lastrowid
    credit_lines = [
        (journal_id, payable['account_id'], description, amount, 0),
        (journal_id, expense['account_id'], description, 0, amount - vat),
    ]
    if vat:
        credit_lines.append((journal_id, input_vat['account_id'], description, 0, vat))

    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        credit_lines
    )
    cursor.execute(
        """
        INSERT INTO supplier_credit_notes (
            company_id, supplier_bill_id, credit_reference, credit_date,
            reason, amount, vat_amount, journal_entry_id, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (company_id, bill['supplier_bill_id'], reference, credit_date, reason, amount, vat,
         journal_id, user_id)
    )
    cursor.execute(
        """
        INSERT INTO audit_logs (user_id, company_id, action, description)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, company_id, 'supplier_credit_note_posted', f'{description} ({journal_number}).')
    )
    return journal_number


def post_supplier_payment(cursor, company_id, user_id, bill, bank, payment_date, amount, reference):
    if accounting_period_is_locked(cursor, company_id, payment_date):
        raise ValueError('This accounting period is locked. The payment was not posted.')

    cursor.execute(
        """
        SELECT supplier_payment_id FROM supplier_payments
        WHERE company_id = %s AND bank_account_id = %s AND payment_reference = %s
        """,
        (company_id, bank['bank_account_id'], reference)
    )
    if cursor.fetchone():
        raise ValueError('A supplier payment already uses this reference on the selected bank account.')

    cursor.execute(
        """
        SELECT jl.account_id
        FROM journal_entries AS je
        INNER JOIN journal_lines AS jl ON jl.journal_entry_id = je.journal_entry_id
        INNER JOIN accounts AS a ON a.account_id = jl.account_id AND a.company_id = je.company_id
        WHERE je.company_id = %s AND je.journal_entry_id = %s AND je.entry_status = 'posted'
          AND jl.debit = 0 AND jl.credit = %s
          AND a.account_type = 'Liability' AND a.account_status = 'active'
        FOR UPDATE
        """,
        (company_id, bill['journal_entry_id'], bill['amount'])
    )
    payable_lines = cursor.fetchall()
    if len(payable_lines) != 1:
        raise ValueError('The original bill needs one valid posting to an active payable account.')

    recognition = prepare_cash_vat(
        cursor, company_id, bill['journal_entry_id'], payment_date, 'input',
        bill['amount'], bill['vat_amount'], amount
    )

    prefix = f'JRN-{payment_date.year}-'
    cursor.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
               + 1 AS next_number
        FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
        """,
        (company_id, f'{prefix}%')
    )
    journal_number = f"{prefix}{int(cursor.fetchone()['next_number']):06d}"
    description = f"Supplier payment for bill {bill['invoice_reference']}"
    cursor.execute(
        """
        INSERT INTO journal_entries (
            company_id, entry_number, reference_number, entry_date, description,
            entry_status, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, journal_number, reference, payment_date, description, user_id)
    )
    journal_id = cursor.lastrowid
    payment_lines = [
        (journal_id, payable_lines[0]['account_id'], description, amount, 0),
        (journal_id, bank['account_id'], description, 0, amount),
    ]
    if recognition and recognition[2]:
        debit, credit, vat = recognition
        payment_lines.extend([
            (journal_id, debit, description, vat, 0),
            (journal_id, credit, description, 0, vat),
        ])
    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        payment_lines
    )
    cursor.execute(
        """
        INSERT INTO supplier_payments (
            company_id, supplier_bill_id, bank_account_id, payment_reference,
            payment_date, amount, journal_entry_id, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (company_id, bill['supplier_bill_id'], bank['bank_account_id'], reference,
         payment_date, amount, journal_id, user_id)
    )
    cursor.execute(
        """
        INSERT INTO audit_logs (user_id, company_id, action, description)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, company_id, 'supplier_payment_posted', f'{description} posted as {journal_number}.')
    )
    if recognition:
        remember_cash_vat(
            cursor, company_id, bill['journal_entry_id'], journal_id,
            journal_id if recognition[2] else None, amount, recognition[2]
        )
    return journal_number


def read_supplier_input_vat(form, gross):
    text = form.get('vat_amount', '').strip() or '0'
    if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', text):
        raise ValueError('Enter input VAT as a non-negative amount with up to two decimal places.')
    vat = Decimal(text)
    if vat >= gross:
        raise ValueError('Input VAT must be less than the total including VAT.')
    if vat and form.get('vat_document_confirmed') != '1':
        raise ValueError('Confirm the supplier document and eligible input VAT amount.')
    return vat


def check_invoice_basis_vat(cursor, company_id, entry_date):
    if read_vat_basis(cursor, company_id, entry_date) != 'invoice_basis':
        raise ValueError('VAT credit notes currently require an invoice-basis document.')


def post_supplier_bill(cursor, company_id, user_id, form, *, received_value=None):
    supplier_id = form.get('supplier_id', type=int)
    expense_id = form.get('expense_id', type=int)
    reference = form.get('invoice_reference', '').strip()
    description = form.get('description', '').strip()
    if not supplier_id or not expense_id or not reference or len(reference) > 100:
        raise ValueError('Select a supplier and expense account and enter a supplier invoice reference.')
    if not description or len(description) > 255:
        raise ValueError('Enter a bill description of up to 255 characters.')

    try:
        bill_text = form.get('bill_date', '')
        due_text = form.get('due_date', '')
        bill_date = date.fromisoformat(bill_text)
        due_date = date.fromisoformat(due_text) if due_text else None
        if bill_date.year < 1000 or bill_text != bill_date.isoformat():
            raise ValueError
        if due_date and (due_date < bill_date or due_text != due_date.isoformat()):
            raise ValueError
    except ValueError:
        raise ValueError('Use a valid bill date and a due date on or after it.') from None

    amount_text = form.get('amount', '').strip()
    if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', amount_text):
        raise ValueError('Enter a positive bill amount with up to two decimal places.')
    amount = Decimal(amount_text)
    if amount <= 0:
        raise ValueError('Enter a positive bill amount.')
    if accounting_period_is_locked(cursor, company_id, bill_date):
        raise ValueError('This accounting period is locked. The bill was not posted.')

    vat = read_supplier_input_vat(form, amount)
    if received_value is not None and amount - vat != received_value:
        raise ValueError('The bill total less eligible VAT must equal the goods receipt value.')
    vat_account_id = document_vat_account(cursor, company_id, bill_date, 'input') if vat else None

    cursor.execute(
        """
        SELECT supplier_id FROM suppliers
        WHERE company_id = %s AND supplier_id = %s AND supplier_status = 'active'
        FOR UPDATE
        """,
        (company_id, supplier_id)
    )
    if not cursor.fetchone():
        raise ValueError('Choose an active supplier for this company.')
    cursor.execute(
        """
        SELECT supplier_bill_id FROM supplier_bills
        WHERE company_id = %s AND supplier_id = %s AND invoice_reference = %s
        """,
        (company_id, supplier_id, reference)
    )
    if cursor.fetchone():
        raise ValueError('This supplier invoice reference has already been posted.')

    cursor.execute(
        """
        SELECT account_id, account_code, account_type FROM accounts
        WHERE company_id = %s AND account_status = 'active'
          AND (account_id = %s OR account_code = '2000')
        FOR UPDATE
        """,
        (company_id, expense_id)
    )
    accounts = cursor.fetchall()
    posting_account = next((row for row in accounts if row['account_id'] == expense_id), {})
    if received_value is None:
        if posting_account.get('account_type') != 'Expense':
            raise ValueError('Choose an active expense account for this company.')
    elif posting_account.get('account_type') != 'Liability' or posting_account.get('account_code') != '2050':
        raise ValueError('The bill requires an active goods received liability account 2050.')
    payable = next((row for row in accounts
                    if row['account_code'] == '2000' and row['account_type'] == 'Liability'), None)
    if not payable:
        raise ValueError('An active Accounts Payable liability account 2000 is required.')

    prefix = f'JRN-{bill_date.year}-'
    cursor.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
               + 1 AS next_number
        FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
        """,
        (company_id, f'{prefix}%')
    )
    journal_number = f"{prefix}{int(cursor.fetchone()['next_number']):06d}"
    cursor.execute(
        """
        INSERT INTO journal_entries (
            company_id, entry_number, reference_number, entry_date, description,
            entry_status, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, journal_number, reference, bill_date, description, user_id)
    )
    journal_id = cursor.lastrowid
    bill_lines = [
        (journal_id, expense_id, description, amount - vat, 0),
        (journal_id, payable['account_id'], description, 0, amount),
    ]
    if vat:
        bill_lines.append((journal_id, vat_account_id, description, vat, 0))

    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        bill_lines
    )
    cursor.execute(
        """
        INSERT INTO supplier_bills (
            company_id, supplier_id, invoice_reference, bill_date, due_date, description,
            amount, vat_amount, journal_entry_id, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (company_id, supplier_id, reference, bill_date, due_date, description,
         amount, vat, journal_id, user_id)
    )
    cursor.execute(
        """
        INSERT INTO audit_logs (user_id, company_id, action, description)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, company_id, 'supplier_bill_posted', f'Supplier bill {reference} posted as {journal_number}.')
    )
    return journal_number


# <Sales Invoice>



@app.route('/business-owner/sales-invoices', methods=['GET', 'POST'])
def sales_invoices():
    from secrets import compare_digest, token_urlsafe

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    posting = request.method == 'POST'
    list_url = url_for('sales_invoices')
    if posting:
        token = request.form.get('csrf_token', '')
        expected = session.get('sales_invoice_csrf', '')
        if not expected or not compare_digest(expected.encode(), token.encode()):
            flash('Refresh the Sales Invoices page and try again.', 'error')
            return redirect(list_url)
        invoice_id = request.form.get('invoice_id', type=int)
        if not invoice_id or invoice_id < 1:
            flash('Choose an invoice to post.', 'error')
            return redirect(list_url)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        if posting:
            connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)
        user_id = session['user_id']
        company = get_active_business_company(cursor, user_id)
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        company_id = company['company_id']

        if posting:
            if not lock_accounting_company(cursor, company_id):
                flash('Business account not found.', 'error')
                return redirect(list_url)
            post_sales_invoice(cursor, company_id, user_id, invoice_id)
            connection.commit()
            flash('Invoice posted to the customer account and General Ledger.', 'success')
            return redirect(list_url)

        cursor.execute(
            """
            SELECT si.sales_invoice_id, si.invoice_number, si.invoice_date, si.due_date,
                   si.total_amount, si.invoice_status, si.journal_entry_id, si.customer_id,
                   c.customer_code,
                   COALESCE(NULLIF(c.trading_name, ''), NULLIF(c.registered_name, ''),
                            CONCAT_WS(' ', c.first_name, c.last_name)) AS customer_name
            FROM sales_invoices AS si
            INNER JOIN customers AS c
                ON c.company_id = si.company_id AND c.customer_id = si.customer_id
            WHERE si.company_id = %s
            ORDER BY si.invoice_date DESC, si.sales_invoice_id DESC
            """,
            (company_id,)
        )
        if 'sales_invoice_csrf' not in session:
            session['sales_invoice_csrf'] = token_urlsafe(32)
        return render_template(
            'sales_invoices.html', company=company, invoices=cursor.fetchall(),
            csrf_token=session['sales_invoice_csrf']
        )
    except ValueError as error:
        flash(str(error), 'error')
        return redirect(list_url)
    except Error:
        app.logger.exception('Sales invoice operation failed')
        flash('Unable to process the sales invoice.', 'error')
        return redirect(url_for('business_owner_dashboard'))
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()


def post_sales_invoice(cursor, company_id, user_id, invoice_id):
    cursor.execute(
        """
        SELECT si.*, c.control_account_id, c.customer_status
        FROM sales_invoices AS si
        INNER JOIN customers AS c
            ON c.company_id = si.company_id AND c.customer_id = si.customer_id
        WHERE si.sales_invoice_id = %s AND si.company_id = %s
        FOR UPDATE
        """,
        (invoice_id, company_id)
    )
    invoice = cursor.fetchone()
    if not invoice:
        raise ValueError('Sales invoice not found for this company.')
    if (invoice['invoice_status'] != 'draft' or invoice['journal_entry_id'] is not None
            or invoice['customer_transaction_id'] is not None):
        raise ValueError('Only an unposted draft invoice can be posted.')
    if invoice['customer_status'] != 'active':
        raise ValueError('The invoice customer must be active before posting.')

    invoice_date = invoice['invoice_date']
    if accounting_period_is_locked(cursor, company_id, invoice_date):
        raise ValueError('This accounting period is locked. The invoice is still a draft.')

    subtotal, vat, total = (invoice[key] for key in ('subtotal', 'vat_amount', 'total_amount'))
    if subtotal <= 0 or vat < 0 or total != subtotal + vat:
        raise ValueError('The invoice totals must be positive and balanced.')
    vat_account_id = document_vat_account(cursor, company_id, invoice_date, 'output') if vat else None

    control_account_id = invoice['control_account_id']
    cursor.execute(
        """
        SELECT account_id, account_code, account_type
        FROM accounts
        WHERE company_id = %s AND account_status = 'active'
          AND (account_id = %s OR account_code = '4000')
        FOR UPDATE
        """,
        (company_id, control_account_id)
    )
    accounts = cursor.fetchall()
    control = next((row for row in accounts if row['account_id'] == control_account_id), None)
    revenue = next((row for row in accounts if row['account_code'] == '4000'), None)
    if (not control or control['account_type'] != 'Asset'
            or not revenue or revenue['account_type'] != 'Income'):
        raise ValueError('The customer needs an active receivables account and sales income account 4000.')

    prefix = f'JRN-{invoice_date.year}-'
    cursor.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
               + 1 AS next_number
        FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
        """,
        (company_id, f'{prefix}%')
    )
    sequence = int(cursor.fetchone()['next_number'])
    journal_number = f'{prefix}{sequence:06d}'
    number = invoice['invoice_number']
    description = f'Sales invoice {number}'
    cursor.execute(
        """
        INSERT INTO journal_entries (
            company_id, entry_number, reference_number, entry_date,
            description, entry_status, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, journal_number, number, invoice_date, description, user_id)
    )
    journal_id = cursor.lastrowid
    lines = [
        (journal_id, control_account_id, description, total, 0),
        (journal_id, revenue['account_id'], description, 0, subtotal),
    ]
    if vat > 0:
        lines.append((journal_id, vat_account_id, description, 0, vat))
    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        lines
    )
    cursor.execute(
        """
        INSERT INTO customer_transactions (
            company_id, customer_id, transaction_number, transaction_type,
            transaction_date, due_date, reference_number, description,
            debit_amount, credit_amount, transaction_status, journal_entry_id, created_by_user_id
        ) VALUES (%s, %s, %s, 'invoice', %s, %s, %s, %s, %s, 0, 'posted', %s, %s)
        """,
        (company_id, invoice['customer_id'], number, invoice_date, invoice['due_date'],
         invoice['reference_number'] or number, description, total, journal_id, user_id)
    )
    transaction_id = cursor.lastrowid
    cursor.execute(
        """
        UPDATE sales_invoices
        SET invoice_status = 'posted', journal_entry_id = %s, customer_transaction_id = %s
        WHERE sales_invoice_id = %s AND company_id = %s
        """,
        (journal_id, transaction_id, invoice_id, company_id)
    )
    cursor.execute(
        """
        INSERT INTO audit_logs (user_id, company_id, action, description)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, company_id, 'sales_invoice_posted', f'Invoice {number} posted as {journal_number}.')
    )


@app.route('/business-owner/sales-invoices/<int:invoice_id>/credit-note', methods=['GET', 'POST'])
def credit_sales_invoice(invoice_id):
    from secrets import compare_digest, token_urlsafe

    if 'user_id' not in session or session.get('role') != 'Business Owner':
        return redirect(url_for('login'))

    posting = request.method == 'POST'
    list_url = url_for('sales_invoices')
    detail_url = url_for('credit_sales_invoice', invoice_id=invoice_id)
    if posting:
        expected = session.get('credit_note_csrf', '')
        token = request.form.get('csrf_token', '')
        if not expected or not compare_digest(expected.encode(), token.encode()):
            flash('Refresh the credit note page and try again.', 'error')
            return redirect(detail_url)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        if posting:
            connection.start_transaction(isolation_level='READ COMMITTED')
        cursor = connection.cursor(dictionary=True)
        user_id = session['user_id']
        company = get_active_business_company(cursor, user_id)
        if not company:
            flash('No active business account was found.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        company_id = company['company_id']
        if posting and not lock_accounting_company(cursor, company_id):
            return redirect(list_url)

        cursor.execute(
            """
            SELECT si.invoice_number, si.invoice_date, si.customer_id, si.vat_amount,
                   si.journal_entry_id, ct.customer_transaction_id, ct.debit_amount
            FROM sales_invoices AS si
            INNER JOIN customer_transactions AS ct
                ON ct.customer_transaction_id = si.customer_transaction_id
               AND ct.company_id = si.company_id AND ct.customer_id = si.customer_id
               AND ct.journal_entry_id = si.journal_entry_id
            WHERE si.sales_invoice_id = %s AND si.company_id = %s
              AND si.invoice_status = 'posted'
              AND ct.transaction_type = 'invoice' AND ct.transaction_status = 'posted'
            """ + (' FOR UPDATE' if posting else ''),
            (invoice_id, company_id)
        )
        invoice = cursor.fetchone()
        if not invoice:
            flash('Choose a posted invoice for this company.', 'error')
            return redirect(list_url)

        cursor.execute(
            """
            SELECT COALESCE(SUM(allocated_amount), 0) AS allocated
            FROM customer_allocations
            WHERE company_id = %s AND customer_id = %s AND invoice_transaction_id = %s
              AND allocation_status = 'active'
            """,
            (company_id, invoice['customer_id'], invoice['customer_transaction_id'])
        )
        outstanding = invoice['debit_amount'] - cursor.fetchone()['allocated']
        if not posting:
            if 'credit_note_csrf' not in session:
                session['credit_note_csrf'] = token_urlsafe(32)
            return render_template(
                'credit_sales_invoice.html', invoice=invoice, outstanding=outstanding,
                csrf_token=session['credit_note_csrf'],
                credit_date=max(date.today(), invoice['invoice_date']).isoformat()
            )

        date_text = request.form.get('credit_date', '')
        try:
            credit_date = date.fromisoformat(date_text)
            if date_text != credit_date.isoformat() or credit_date < invoice['invoice_date']:
                raise ValueError
        except ValueError:
            raise ValueError('Enter a credit date on or after the invoice date.') from None
        amount_text = request.form.get('amount', '').strip()
        if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', amount_text):
            raise ValueError('Enter an amount with up to two decimal places.')
        amount = Decimal(amount_text)
        if not 0 < amount <= outstanding:
            raise ValueError('Enter a positive credit no larger than the invoice outstanding amount.')
        reference = request.form.get('reference', '').strip()
        reason = request.form.get('reason', '').strip()
        if not reference or len(reference) > 100 or not reason or len(reason) > 120:
            raise ValueError('Enter a reference of up to 100 characters and a reason of up to 120 characters.')

        vat_text = request.form.get('vat_amount', '').strip() or '0'
        if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', vat_text):
            raise ValueError('Enter a VAT amount with up to two decimal places.')
        vat = Decimal(vat_text)
        if vat >= amount or vat > invoice['vat_amount']:
            raise ValueError('Credit VAT must be less than the gross credit and within the original invoice VAT.')
        credit_number = post_invoice_credit_note(
            cursor, company_id, user_id, invoice, credit_date, amount, reference, reason, vat
        )
        connection.commit()
        flash(f'Credit note {credit_number} posted and applied to the invoice.', 'success')
        return redirect(list_url)
    except ValueError as error:
        flash(str(error), 'error')
        return redirect(detail_url)
    except Error:
        app.logger.exception('Sales credit note operation failed')
        flash('Unable to process the credit note.', 'error')
        return redirect(list_url)
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            if connection.in_transaction:
                connection.rollback()
            connection.close()


def post_invoice_credit_note(cursor, company_id, user_id, invoice, credit_date,
                             amount, reference, reason, vat):
    if accounting_period_is_locked(cursor, company_id, credit_date):
        raise ValueError('This accounting period is locked. The credit note was not posted.')

    if invoice['vat_amount']:
        check_invoice_basis_vat(cursor, company_id, credit_date)

    customer_id = invoice['customer_id']
    cursor.execute(
        """
        SELECT transaction_number FROM customer_transactions
        WHERE company_id = %s AND customer_id = %s
          AND transaction_type = 'credit_note' AND reference_number = %s
        LIMIT 1
        """,
        (company_id, customer_id, reference)
    )
    if cursor.fetchone():
        raise ValueError('A credit note already uses this customer reference.')

    cursor.execute(
        """
        SELECT jl.account_id, jl.debit, jl.credit, a.account_code, a.account_type, a.account_status
        FROM journal_lines AS jl
        INNER JOIN journal_entries AS je
            ON je.journal_entry_id = jl.journal_entry_id AND je.company_id = %s
        INNER JOIN accounts AS a
            ON a.account_id = jl.account_id AND a.company_id = je.company_id
        WHERE jl.journal_entry_id = %s AND je.entry_status = 'posted'
        FOR UPDATE
        """,
        (company_id, invoice['journal_entry_id'])
    )
    lines = cursor.fetchall()
    gross = invoice['debit_amount']
    original_vat = invoice['vat_amount']
    receivables = next((line for line in lines if line['account_type'] == 'Asset'
                        and line['debit'] == gross and line['credit'] == 0), None)
    revenue = next((line for line in lines if line['account_type'] == 'Income'
                    and line['credit'] == gross - original_vat and line['debit'] == 0), None)
    output_vat = next((line for line in lines if line['account_type'] == 'Liability'
                       and line['account_code'] == '2100'
                       and line['credit'] == original_vat and line['debit'] == 0), None)
    if (len(lines) != (3 if original_vat else 2) or not receivables or not revenue
            or (original_vat and not output_vat)
            or any(line['account_status'] != 'active' for line in lines)):
        raise ValueError('The invoice needs valid postings to active receivables, revenue and applicable VAT accounts.')

    if original_vat:
        cursor.execute(
            """
            SELECT COALESCE(SUM(ca.allocated_amount), 0) AS gross_credited,
                   COALESCE(SUM((
                       SELECT SUM(jl.debit - jl.credit) FROM journal_lines AS jl
                       WHERE jl.journal_entry_id = ct.journal_entry_id AND jl.account_id = %s
                   )), 0) AS vat_credited
            FROM customer_allocations AS ca
            INNER JOIN customer_transactions AS ct
                ON ct.company_id = ca.company_id AND ct.customer_id = ca.customer_id
               AND ct.customer_transaction_id = ca.payment_transaction_id
            WHERE ca.company_id = %s AND ca.customer_id = %s
              AND ca.invoice_transaction_id = %s AND ca.allocation_status = 'active'
              AND ct.transaction_type = 'credit_note' AND ct.transaction_status = 'posted'
            """,
            (output_vat['account_id'], company_id, customer_id, invoice['customer_transaction_id'])
        )
        credited = cursor.fetchone()
        if vat > original_vat - credited['vat_credited']:
            raise ValueError('Credit VAT exceeds the VAT remaining on this invoice.')
        if amount - vat > gross - original_vat - (credited['gross_credited'] - credited['vat_credited']):
            raise ValueError('The credit excluding VAT exceeds the original invoice’s remaining net amount.')

    prefix = f'JRN-{credit_date.year}-'
    cursor.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
               + 1 AS next_number
        FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
        """,
        (company_id, f'{prefix}%')
    )
    sequence = int(cursor.fetchone()['next_number'])
    journal_number = f'{prefix}{sequence:06d}'
    credit_number = f'CRN-{credit_date.year}-{sequence:06d}'
    description = f"Credit note {credit_number} for {invoice['invoice_number']}: {reason}"
    cursor.execute(
        """
        INSERT INTO journal_entries (
            company_id, entry_number, reference_number, entry_date, description,
            entry_status, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, journal_number, reference, credit_date, description, user_id)
    )
    journal_id = cursor.lastrowid
    credit_lines = [
        (journal_id, revenue['account_id'], description, amount - vat, 0),
        (journal_id, receivables['account_id'], description, 0, amount),
    ]
    if vat:
        credit_lines.append((journal_id, output_vat['account_id'], description, vat, 0))
    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        credit_lines
    )
    cursor.execute(
        """
        INSERT INTO customer_transactions (
            company_id, customer_id, transaction_number, transaction_type,
            transaction_date, reference_number, description, debit_amount, credit_amount,
            transaction_status, journal_entry_id, created_by_user_id
        ) VALUES (%s, %s, %s, 'credit_note', %s, %s, %s, 0, %s, 'posted', %s, %s)
        """,
        (company_id, customer_id, credit_number, credit_date, reference, description,
         amount, journal_id, user_id)
    )
    credit_id = cursor.lastrowid
    cursor.execute(
        """
        INSERT INTO customer_allocations (
            company_id, customer_id, payment_transaction_id, invoice_transaction_id,
            allocated_amount, allocation_date, allocation_status, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, %s, 'active', %s)
        """,
        (company_id, customer_id, credit_id, invoice['customer_transaction_id'],
         amount, credit_date, user_id)
    )
    cursor.execute(
        """
        INSERT INTO audit_logs (user_id, company_id, action, description)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, company_id, 'customer_credit_note_posted', description)
    )
    return credit_number


@app.route('/business-owner/create-sales-invoice', methods=['GET', 'POST'])
def create_sales_invoice():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    if session.get('role') != 'Business Owner':
        flash("You are not authorised to access this page.", "error")
        return redirect(url_for('business_owner_dashboard'))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    customers = []
    today = date.today().isoformat()

    try:
        company = get_active_business_company(
            cursor, session['user_id']
        )

        company_id = company['company_id']

        cursor.execute("""
            SELECT customer_id, customer_code, customer_type,
                   first_name, last_name, registered_name,
                   trading_name
            FROM customers
            WHERE company_id = %s
              AND customer_status = 'active'
            ORDER BY customer_code
        """, (company_id,))

        customers = cursor.fetchall()

        if request.method == 'GET':
            selected_customer_id = request.args.get(
                'customer_id', ''
            )

            return render_template(
                'create_sales_invoice.html',
                customers=customers,
                today=today,
                selected_customer_id=selected_customer_id
            )

        customer_id = request.form.get('customer_id')

        invoice_date = date.fromisoformat(
            request.form.get('invoice_date', '')
        )

        due_date_value = request.form.get('due_date', '').strip()

        due_date = (
            date.fromisoformat(due_date_value)
            if due_date_value else None
        )

        reference_number = request.form.get(
            'reference_number', ''
        ).strip()

        invoice_description = request.form.get(
            'invoice_description', ''
        ).strip()

        if len(reference_number) > 100:
            raise ValueError("Reference number is too long.")

        if len(invoice_description) > 255:
            raise ValueError("Invoice description is too long.")

        if due_date and due_date < invoice_date:
            raise ValueError("Due date cannot be before invoice date.")

        cursor.execute("""
            SELECT customer_id
            FROM customers
            WHERE customer_id = %s
              AND company_id = %s
              AND customer_status = 'active'
        """, (customer_id, company_id))

        if not cursor.fetchone():
            raise ValueError("Please select a valid active customer.")

        descriptions = request.form.getlist('line_description[]')
        quantities = request.form.getlist('quantity[]')
        unit_prices = request.form.getlist('unit_price[]')
        vat_rates = request.form.getlist('vat_rate[]')

        if not (
            len(descriptions) == len(quantities)
            == len(unit_prices) == len(vat_rates)
        ):
            raise ValueError("Invalid invoice line information.")

        if not descriptions:
            raise ValueError("Add at least one invoice item.")

        lines = []

        subtotal_total = Decimal('0.00')
        vat_total = Decimal('0.00')
        invoice_total = Decimal('0.00')

        money_round = Decimal('0.01')

        for description, quantity, unit_price, vat_rate in zip(
            descriptions, quantities, unit_prices, vat_rates
        ):
            description = description.strip()

            if not description or len(description) > 255:
                raise ValueError("Each item needs a valid description.")

            try:
                quantity = Decimal(quantity)
                unit_price = Decimal(unit_price)

                if vat_rate == 'exempt':
                    vat_rate = Decimal('0.00')
                else:
                    vat_rate = Decimal(vat_rate)

            except InvalidOperation:
                raise ValueError("Invalid invoice item amounts.")

            if not quantity.is_finite() or not unit_price.is_finite():
                raise ValueError("Invalid invoice item amounts.")

            if not vat_rate.is_finite():
                raise ValueError("Invalid VAT rate.")

            if quantity <= 0:
                raise ValueError("Quantity must be greater than zero.")

            if unit_price < 0:
                raise ValueError("Unit price cannot be negative.")

            if vat_rate not in (
                Decimal('0.00'),
                Decimal('15.00')
            ):
                raise ValueError("Invalid VAT rate selected.")

            if quantity.as_tuple().exponent < -4:
                raise ValueError(
                    "Quantity can have up to 4 decimal places."
                )

            if unit_price.as_tuple().exponent < -2:
                raise ValueError(
                    "Unit price can have up to 2 decimal places."
                )

            if quantity > Decimal('9999999999999.9999'):
                raise ValueError("Quantity is too large.")

            if unit_price > Decimal('9999999999999.99'):
                raise ValueError("Unit price is too large.")

            line_subtotal = (
                quantity * unit_price
            ).quantize(money_round, rounding=ROUND_HALF_UP)

            line_vat = (
                line_subtotal * vat_rate / Decimal('100')
            ).quantize(money_round, rounding=ROUND_HALF_UP)

            line_total = line_subtotal + line_vat

            lines.append({
                'description': description,
                'quantity': quantity,
                'unit_price': unit_price,
                'vat_rate': vat_rate,
                'subtotal': line_subtotal,
                'vat': line_vat,
                'total': line_total
            })

            subtotal_total += line_subtotal
            vat_total += line_vat
            invoice_total += line_total

        # Start a fresh transaction for invoice saving
        connection.commit()
        connection.start_transaction()

        cursor.execute("""
            SELECT company_id
            FROM companies
            WHERE company_id = %s
            FOR UPDATE
        """, (company_id,))

        cursor.fetchone()

        cursor.execute("""
            SELECT invoice_number
            FROM sales_invoices
            WHERE company_id = %s
              AND invoice_number LIKE %s
            ORDER BY sales_invoice_id DESC
            LIMIT 1
        """, (company_id, f"INV-{invoice_date.year}-%"))

        last_invoice = cursor.fetchone()

        if last_invoice:
            last_number = int(
                last_invoice['invoice_number'].split('-')[-1]
            )
            next_number = last_number + 1
        else:
            next_number = 1

        invoice_number = (
            f"INV-{invoice_date.year}-{next_number:06d}"
        )

        cursor.execute("""
            INSERT INTO sales_invoices (
                company_id,
                customer_id,
                invoice_number,
                invoice_date,
                due_date,
                reference_number,
                invoice_description,
                subtotal,
                vat_amount,
                total_amount,
                invoice_status,
                created_by_user_id
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, 'draft', %s
            )
        """, (
            company_id,
            customer_id,
            invoice_number,
            invoice_date,
            due_date,
            reference_number or None,
            invoice_description or None,
            subtotal_total,
            vat_total,
            invoice_total,
            session['user_id']
        ))

        sales_invoice_id = cursor.lastrowid

        for line in lines:
            cursor.execute("""
                INSERT INTO sales_invoice_lines (
                    sales_invoice_id,
                    company_id,
                    line_description,
                    quantity,
                    unit_price,
                    vat_rate,
                    line_subtotal,
                    vat_amount,
                    line_total
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                sales_invoice_id,
                company_id,
                line['description'],
                line['quantity'],
                line['unit_price'],
                line['vat_rate'],
                line['subtotal'],
                line['vat'],
                line['total']
            ))

        connection.commit()

        flash(
            f"Invoice {invoice_number} saved successfully as a draft.",
            "success"
        )

        return redirect(url_for('sales_invoices'))

    except (ValueError, InvalidOperation) as error:
        connection.rollback()

        flash(str(error), "error")

        return render_template(
            'create_sales_invoice.html',
            customers=customers,
            today=today,
            selected_customer_id=request.args.get(
                'customer_id', ''
            )
        )

    except Exception:
        connection.rollback()
        raise

    finally:
        cursor.close()
        connection.close()


# ============================================================
# RUN FLASK APPLICATION
# ============================================================

register_inventory(
    app, get_db_connection, get_active_business_company, lock_accounting_company,
    accounting_period_is_locked, post_supplier_bill, read_supplier_input_vat,
)

if __name__ == '__main__':

    try:

        connection = get_db_connection()

        print("MySQL database connected successfully")

        connection.close()

    except Error as e:

        print("Database connection failed:", e)

    app.run(debug=True)
