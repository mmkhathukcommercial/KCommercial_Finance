
from flask import Flask, render_template, request, redirect, url_for, session, flash
from mysql.connector import Error
from db import get_db_connection
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, date, timedelta
import os
import re
import calendar

# ============================================================
# APPLICATION CONFIGURATION
# ============================================================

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
        ('1500', 'Equipment', 'Asset', 'Non-current Asset'),
        ('1510', 'Accumulated Depreciation', 'Asset', 'Contra Asset'),

        # Liabilities
        ('2000', 'Accounts Payable', 'Liability', 'Current Liability'),
        ('2100', 'VAT Output', 'Liability', 'Current Liability'),
        ('2200', 'PAYE Payable', 'Liability', 'Current Liability'),
        ('2300', 'UIF Payable', 'Liability', 'Current Liability'),
        ('2400', 'SDL Payable', 'Liability', 'Current Liability'),
        ('2500', 'Loans Payable', 'Liability', 'Long-term Liability'),

        # Equity
        ('3000', "Owner's Capital", 'Equity', 'Capital'),
        ('3100', "Owner's Drawings", 'Equity', 'Drawings'),
        ('3200', 'Retained Earnings', 'Equity', 'Retained Earnings'),

        # Income
        ('4000', 'Sales Revenue', 'Income', 'Operating Income'),
        ('4100', 'Service Revenue', 'Income', 'Operating Income'),
        ('4200', 'Other Income', 'Income', 'Other Income'),

        # Expenses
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

    query = """
        INSERT IGNORE INTO accounts (
            company_id,
            account_code,
            account_name,
            account_type,
            account_subtype,
            is_system_account
        )
        VALUES (%s, %s, %s, %s, %s, %s)
    """

    account_values = [
        (
            company_id,
            code,
            name,
            account_type,
            subtype,
            True
        )
        for code, name, account_type, subtype in default_accounts
    ]

    cursor.executemany(query, account_values)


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

            users = cursor.fetchall()

            if not users:
                flash("Invalid email or password.", "error")
                return redirect(url_for('login'))

            valid_user = None

            for account in users:

                if check_password_hash(
                    account['password_hash'],
                    password
                ):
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

            else:
                session.clear()
                flash("Your account role is not recognised.", "error")
                return redirect(url_for('login'))

        except Error as e:

            print("Login database error:", e)

            flash(
                "Unable to connect to the database. Please try again.",
                "error"
            )

            return redirect(url_for('login'))

        finally:

            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    return render_template('login.html')


# ============================================================
# LOGOUT
# ============================================================

@app.route('/logout')
def logout():

    session.clear()

    flash(
        "You have successfully logged out.",
        "login_success"
    )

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
                flash(
                    'Enter a valid 13-digit South African ID number.',
                    'error'
                )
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
                flash(
                    'Enter a valid 10-digit business contact number.',
                    'error'
                )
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
                'Sole Proprietor',
                'Partnership',
                'Private Company',
                'Public Company',
                'Non-Profit Company',
                'Close Corporation',
                'Other'
            }

            if business_type not in allowed_business_types:
                flash('Select a valid business type.', 'error')
                return render_template('businessOwner_register.html')

            allowed_industries = {
                'Retail',
                'Construction',
                'Manufacturing',
                'Technology',
                'Agriculture',
                'Transport',
                'Hospitality',
                'Professional Services',
                'Other'
            }

            if industry not in allowed_industries:
                flash('Select a valid industry.', 'error')
                return render_template('businessOwner_register.html')

            if vat_registered not in {'Yes', 'No'}:
                flash('Select a valid VAT registration option.', 'error')
                return render_template('businessOwner_register.html')

            if vat_registered == 'Yes' and not vat_number:
                flash(
                    'Enter your VAT number if your business is VAT registered.',
                    'error'
                )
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

            if payroll_required not in {'Yes', 'No'}:
                flash('Select a valid payroll option.', 'error')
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
                INSERT INTO companies (
                    registered_name,
                    trading_name,
                    registration_number,
                    business_type,
                    industry,
                    business_email,
                    business_phone,
                    physical_address,
                    city,
                    province,
                    postal_address,
                    website,
                    income_tax_number,
                    vat_registered,
                    vat_number,
                    paye_number,
                    uif_number,
                    sdl_number,
                    number_of_employees,
                    created_by_user_id,
                    business_start_date,
                    financial_year_end_month,
                    payroll_required
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s
                )
                """,
                (
                    registered_name,
                    trading_name,
                    registration_number,
                    business_type,
                    industry,
                    business_email,
                    business_phone,
                    physical_address,
                    city,
                    province,
                    postal_address,
                    website,
                    income_tax,
                    vat_registered,
                    vat_number,
                    paye_number,
                    uif_number,
                    sdl_number,
                    employees,
                    user_id,
                    business_start_date,
                    financial_year,
                    payroll_required
                )
            )

            company_id = cursor.lastrowid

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
                    user_id,
                    company_id,
                    membership_status,
                    invited_by_user_id
                )
                VALUES (%s, %s, %s, %s)
                """,
                (user_id, company_id, 'active', user_id)
            )

            cursor.execute(
                """
                INSERT INTO user_company_roles (
                    user_id,
                    company_id,
                    role_id,
                    assigned_by_user_id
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
                'Bookkeeping',
                'Cashbook Management',
                'Accounts Payable and Receivable',
                'Financial Reporting',
                'Journal Entries',
                'Financial Statements',
                'Payroll Management',
                'Tax Administration',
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

            flash(
                'Registration could not be completed. Please try again.',
                'error'
            )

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

            flash(
                'An unexpected error occurred. Please try again.',
                'error'
            )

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

            provider_type = request.form.get(
                'provider_type', ''
            ).strip()

            business_name = request.form.get(
                'business_name', ''
            ).strip()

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

            service_areas = request.form.get(
                'service_areas', ''
            ).strip()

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

                if not re.fullmatch(
                    r'[A-Za-z0-9]{3,30}',
                    identity_number
                ):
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
                email_pattern,
                business_email
            ):
                flash('Enter a valid business email address.', 'error')
                return render_template('serviceProvider_register.html')

            if business_phone and not re.fullmatch(
                r'\d{10}',
                business_phone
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
                'registered_business',
                'sole_proprietor',
                'informal_business',
                'individual',
                'partnership',
                'cooperative',
                'non_profit',
                'other'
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
                'less_than_1',
                '1_2',
                '3_5',
                '6_10',
                'more_than_10'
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
                INSERT INTO service_provider_profiles (
                    user_id,
                    provider_type,
                    business_name,
                    trading_name,
                    registration_number,
                    business_email,
                    business_phone,
                    physical_address,
                    city,
                    province,
                    website,
                    category,
                    services,
                    description,
                    experience,
                    delivery_method,
                    service_areas,
                    operating_hours,
                    terms_accepted_at,
                    privacy_accepted_at,
                    verification_consent_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                """,
                (
                    user_id,
                    provider_type,
                    business_name,
                    trading_name,
                    registration_number,
                    business_email,
                    business_phone,
                    physical_address,
                    city,
                    province,
                    website,
                    category,
                    services,
                    description,
                    experience,
                    delivery_method,
                    service_areas,
                    operating_hours,
                    accepted_at,
                    accepted_at,
                    accepted_at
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

        cursor.execute(
            """
            SELECT
                notification_id,
                title,
                message,
                is_read,
                created_at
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
            WHERE user_id = %s
            AND is_read = FALSE
            """,
            (user_id,)
        )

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

        cursor.execute(
            """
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

        cursor.execute(
            """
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
        'January': 1,
        'February': 2,
        'March': 3,
        'April': 4,
        'May': 5,
        'June': 6,
        'July': 7,
        'August': 8,
        'September': 9,
        'October': 10,
        'November': 11,
        'December': 12
    }

    financial_year_end = month_numbers.get(
        financial_year_end_month,
        12
    )

    if today.month <= financial_year_end:

        if financial_year_end < 12:

            financial_year_start = date(
                today.year - 1,
                financial_year_end + 1,
                1
            )

        else:

            financial_year_start = date(
                today.year,
                1,
                1
            )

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
        """,
        (
            company_id,
            company_id,
            financial_year_start,
            today
        )
    )

    financial_totals = cursor.fetchone()

    total_income = float(
        financial_totals['total_income'] or 0
    )

    total_expenses = float(
        financial_totals['total_expenses'] or 0
    )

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
        """,
        (
            company_id,
            company_id,
            chart_start_date,
            today
        )
    )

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
            {
                'income': 0,
                'expenses': 0
            }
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

        ORDER BY
            je.entry_date DESC,
            je.journal_entry_id DESC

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

        ORDER BY
            due_date IS NULL,
            due_date ASC,
            task_id DESC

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
        cursor.execute(
            """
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

        # Check whether the selected business is still linked to the owner
        active_company_id = session.get('active_company_id')

        current_company = None

        if active_company_id:

            for company in business_accounts:

                if company['company_id'] == active_company_id:
                    current_company = company
                    break

        # If no valid business is selected, use the first linked business
        if current_company is None:

            current_company = business_accounts[0]

            session['active_company_id'] = current_company['company_id']

        company_name = (
            current_company['trading_name']
            or current_company['registered_name']
            or 'Business name'
        )

        # Retrieve dashboard information for the selected business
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
    user_notifications, unread_count = get_notifications(
        session['user_id']
    )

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

        cursor.execute(
            """
            SELECT companies.company_id
            FROM companies
            INNER JOIN company_users
                ON companies.company_id = company_users.company_id
            WHERE companies.company_id = %s
            AND company_users.user_id = %s
            AND company_users.membership_status = 'active'
            LIMIT 1
            """,
            (
                company_id,
                session['user_id']
            )
        )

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

        business_type = request.form.get(
            'business_type', ''
        ).strip()

        industry = request.form.get(
            'industry', ''
        ).strip()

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

        required_fields = [
            trading_name,
            registered_name,
            business_type,
            industry,
            business_email,
            business_phone,
            physical_address,
            city,
            province,
            vat_registered,
            employees,
            start_date,
            financial_year,
            payroll_required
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
            'Sole Proprietor',
            'Partnership',
            'Private Company',
            'Public Company',
            'Non-Profit Company',
            'Close Corporation',
            'Other'
        }

        if business_type not in allowed_business_types:

            flash(
                'Select a valid business type.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        allowed_industries = {
            'Retail',
            'Construction',
            'Manufacturing',
            'Technology',
            'Agriculture',
            'Transport',
            'Hospitality',
            'Professional Services',
            'Other'
        }

        if industry not in allowed_industries:

            flash(
                'Select a valid industry.',
                'error'
            )

            return redirect(url_for('add_business_account'))

        if vat_registered not in {'Yes', 'No'}:

            flash(
                'Select a valid VAT registration option.',
                'error'
            )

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

            flash(
                'Select a valid payroll option.',
                'error'
            )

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
                registered_name,
                trading_name,
                registration_number,
                business_type,
                industry,
                business_email,
                business_phone,
                physical_address,
                city,
                province,
                postal_address,
                website,
                income_tax_number,
                vat_registered,
                vat_number,
                paye_number,
                uif_number,
                sdl_number,
                number_of_employees,
                created_by_user_id,
                business_start_date,
                financial_year_end_month,
                payroll_required
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s
            )
            """,
            (
                registered_name,
                trading_name,
                registration_number,
                business_type,
                industry,
                business_email,
                business_phone,
                physical_address,
                city,
                province,
                postal_address,
                website,
                income_tax,
                vat_registered,
                vat_number,
                paye_number,
                uif_number,
                sdl_number,
                employees,
                session['user_id'],
                business_start_date,
                financial_year,
                payroll_required
            )
        )

        new_company_id = cursor.lastrowid

        create_default_chart_of_accounts(
            cursor,
            new_company_id
        )

        cursor.execute(
            """
            INSERT INTO company_users (
                user_id,
                company_id,
                membership_status,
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
                user_id,
                company_id,
                role_id,
                assigned_by_user_id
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


# ============================================================
# RUN FLASK APPLICATION
# ============================================================

if __name__ == '__main__':

    try:

        connection = get_db_connection()

        print("MySQL database connected successfully")

        connection.close()

    except Error as e:

        print("Database connection failed:", e)

    app.run(debug=True)
