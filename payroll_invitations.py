import hashlib
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from urllib.parse import urlsplit

from flask import flash, redirect, render_template, request, session, url_for
from mysql.connector import Error
from werkzeug.security import generate_password_hash

TOKEN_PATTERN = re.compile(r'[A-Za-z0-9_-]{43}')
EMAIL_PATTERN = re.compile(r'[A-Za-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')
INVALID_LINK = 'This invitation is invalid, expired, or already used. Ask your company for a new invitation.'


def mail_settings(cursor):
    base = os.environ.get('KCF_INVITE_BASE_URL', '').strip().rstrip('/')
    try:
        parsed = urlsplit(base)
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError
        local = parsed.hostname in {'localhost', '127.0.0.1', '::1'}
    except ValueError:
        raise ValueError('Set KCF_INVITE_BASE_URL to your application URL.') from None

    outbox = os.environ.get('KCF_INVITE_TEST_OUTBOX', '').strip()
    sender = os.environ.get('KCF_SMTP_FROM', '').strip()
    if outbox:
        cursor.execute('SELECT DATABASE() AS name')
        if (cursor.fetchone()['name'].casefold() != 'kcommercial_finance_test' or not local
                or parsed.scheme not in {'http', 'https'}):
            raise ValueError('The invitation test outbox requires the test database and a local application URL.')
        return base, sender or 'payroll@example.test', Path(outbox), None
    if parsed.scheme != 'https':
        raise ValueError('Set KCF_INVITE_BASE_URL to your public HTTPS application URL for email delivery.')

    host = os.environ.get('KCF_SMTP_HOST', '').strip()
    user = os.environ.get('KCF_SMTP_USER', '')
    password = os.environ.get('KCF_SMTP_PASSWORD', '')
    try:
        port = int(os.environ.get('KCF_SMTP_PORT', '587'))
    except ValueError:
        port = 0
    if not host or not EMAIL_PATTERN.fullmatch(sender) or not 1 <= port <= 65535 or bool(user) != bool(password):
        raise ValueError('Complete the KCF SMTP settings before sending employee invitations.')
    return base, sender, None, (host, port, user, password)


def digest(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def invite_employee(cursor, company, user_id, form):
    number = form.get('employee_number', '').strip()
    email = form.get('employee_email', '').strip().lower()
    if not number or len(number) > 30 or len(email) > 150 or not EMAIL_PATTERN.fullmatch(email):
        raise ValueError('Enter an employee number and valid email address.')
    company_id = company['company_id']
    cursor.execute(
        """
        SELECT e.employee_id FROM payroll_employees AS e
        LEFT JOIN payroll_employee_accounts AS a ON a.company_id = e.company_id AND a.employee_id = e.employee_id
        WHERE e.company_id = %s AND e.employee_number = %s AND a.employee_id IS NULL
        """,
        (company_id, number)
    )
    employee = cursor.fetchone()
    if not employee:
        raise ValueError('Choose an employee profile in this company that has no linked login.')
    cursor.execute('SELECT user_id FROM users WHERE email = %s', (email,))
    if cursor.fetchone():
        raise ValueError('This email already has a KCF account. Use the existing-login workflow.')
    base, sender, outbox, smtp = mail_settings(cursor)
    token = token_urlsafe(32)
    employee_id = employee['employee_id']
    cursor.execute(
        """
        UPDATE payroll_employee_invitations SET revoked_at = UTC_TIMESTAMP()
        WHERE company_id = %s AND employee_id = %s AND used_at IS NULL AND revoked_at IS NULL
        """,
        (company_id, employee_id)
    )
    expires = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) + timedelta(hours=24)
    cursor.execute(
        """
        INSERT INTO payroll_employee_invitations (company_id, employee_id, email, token_hash,
                                                 invited_by_user_id, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (company_id, employee_id, email, digest(token), user_id, expires)
    )
    invitation_id = cursor.lastrowid
    company_name = company['trading_name'] or company['registered_name']
    message = EmailMessage()
    message['From'] = sender
    message['To'] = email
    message['Subject'] = 'Your KCF employee invitation'
    message.set_content(
        f'{company_name} invited you to access your KCF employee account.\n\n'
        f'Set your password using this link within 24 hours:\n{base}/payroll/accept-invitation#{token}\n'
    )
    return invitation_id, message, outbox, smtp


def deliver_invitation(delivery):
    invitation_id, message, outbox, smtp = delivery
    if outbox is not None:
        outbox.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = outbox / f'employee-invitation-{invitation_id}.eml'
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as handle:
            handle.write(message.as_bytes())
        return 'Invitation saved to the local test outbox.'

    host, port, user, password = smtp
    context = ssl.create_default_context()
    client = (smtplib.SMTP_SSL(host, port, timeout=10, context=context) if port == 465
              else smtplib.SMTP(host, port, timeout=10))
    with client:
        if port != 465:
            client.starttls(context=context)
        if user:
            client.login(user, password)
        client.send_message(message)
    return 'Employee invitation sent.'


def accept_invitation(cursor, lock_company, token, password_hash):
    hashed_token = digest(token)
    cursor.execute(
        'SELECT company_id FROM payroll_employee_invitations WHERE token_hash = %s',
        (hashed_token,)
    )
    candidate = cursor.fetchone()
    if not candidate or not lock_company(cursor, candidate['company_id']):
        raise ValueError(INVALID_LINK)
    company_id = candidate['company_id']
    cursor.execute(
        """
        SELECT invitation_id, employee_id, email
        FROM payroll_employee_invitations
        WHERE company_id = %s AND token_hash = %s AND used_at IS NULL AND revoked_at IS NULL
          AND expires_at > UTC_TIMESTAMP()
        FOR UPDATE
        """,
        (company_id, hashed_token)
    )
    invitation = cursor.fetchone()
    if not invitation:
        raise ValueError(INVALID_LINK)

    employee_id = invitation['employee_id']
    cursor.execute(
        """
        SELECT e.employee_name FROM payroll_employees AS e
        LEFT JOIN payroll_employee_accounts AS a ON a.company_id = e.company_id AND a.employee_id = e.employee_id
        WHERE e.company_id = %s AND e.employee_id = %s AND a.employee_id IS NULL
        """,
        (company_id, employee_id)
    )
    employee = cursor.fetchone()
    cursor.execute('SELECT user_id FROM users WHERE email = %s', (invitation['email'],))
    if not employee or cursor.fetchone():
        raise ValueError(INVALID_LINK)

    cursor.execute('SELECT role_id FROM roles WHERE role_name = %s', ('Employee',))
    role = cursor.fetchone()
    if not role:
        raise ValueError('Employee sign-in is unavailable. Contact your company.')
    role_id = role['role_id']
    names = employee['employee_name'].split(maxsplit=1)
    cursor.execute(
        """
        INSERT INTO users (first_name, last_name, email, password_hash, account_status)
        VALUES (%s, %s, %s, %s, 'active')
        """,
        (names[0][:100], (names[1] if len(names) > 1 else '')[:100], invitation['email'], password_hash)
    )
    user_id = cursor.lastrowid
    cursor.execute('INSERT INTO user_roles (user_id, role_id) VALUES (%s, %s)', (user_id, role_id))
    cursor.execute(
        "INSERT INTO company_users (user_id, company_id, membership_status) VALUES (%s, %s, 'active')",
        (user_id, company_id)
    )
    cursor.execute(
        'INSERT INTO user_company_roles (user_id, company_id, role_id) VALUES (%s, %s, %s)',
        (user_id, company_id, role_id)
    )
    cursor.execute(
        'INSERT INTO payroll_employee_accounts (company_id, employee_id, user_id) VALUES (%s, %s, %s)',
        (company_id, employee_id, user_id)
    )
    cursor.execute(
        'UPDATE payroll_employee_invitations SET used_at = UTC_TIMESTAMP() WHERE invitation_id = %s',
        (invitation['invitation_id'],)
    )
    cursor.execute(
        'INSERT INTO audit_logs (user_id, company_id, action, description) VALUES (%s, %s, %s, %s)',
        (user_id, company_id, 'payroll_invitation_accepted', f'Invitation #{invitation["invitation_id"]}')
    )


def register_payroll_invitations(app, connect, lock_company):
    @app.route('/payroll/accept-invitation', methods=['GET', 'POST'])
    def accept_payroll_invitation():
        headers = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}
        if request.method == 'GET':
            csrf = session.setdefault('payroll_invite_csrf', token_urlsafe(32))
            return render_template('accept_payroll_invitation.html', csrf_token=csrf), 200, headers

        csrf = session.get('payroll_invite_csrf', '')
        form = request.form
        token = form.get('token', '')
        print(
            "Invite submit:",
            "session_present=", bool(csrf),
            "csrf_matches=", bool(csrf) and compare_digest(
                csrf.encode(), form.get('csrf_token', '').encode()
            ),
           "token_format_ok=", bool(TOKEN_PATTERN.fullmatch(token)),
            flush=True,
        )

        if (not csrf or not compare_digest(csrf.encode(), form.get('csrf_token', '').encode())
                or not TOKEN_PATTERN.fullmatch(token)):
            return INVALID_LINK, 400, headers
        password = form.get('password', '')
        if not 12 <= len(password) <= 128 or password != form.get('confirm_password'):
            return render_template(
                'accept_payroll_invitation.html', csrf_token=csrf, token=token,
                error='Use 12 to 128 characters and enter the same password twice.'
            ), 400, headers

        connection = cursor = None
        try:
            connection = connect()
            connection.start_transaction(isolation_level='READ COMMITTED')
            cursor = connection.cursor(dictionary=True)
            # Reject stale tokens before performing password hashing.
            cursor.execute(
                """
                SELECT 1 FROM payroll_employee_invitations
                WHERE token_hash = %s AND used_at IS NULL AND revoked_at IS NULL
                  AND expires_at > UTC_TIMESTAMP()
                """,
                (digest(token),)
            )
            if not cursor.fetchone():
                return INVALID_LINK, 400, headers
            accept_invitation(cursor, lock_company, token, generate_password_hash(password))
            connection.commit()
        except ValueError as error:
            return str(error), 400, headers
        except Error as error:
            if error.errno == 1062:
                key = re.search(r"for key ['\`]([A-Za-z0-9_.$]+)['\`]", str(error))
                print(
                    "Invite submit: duplicate database value (1062), key=",
                    key.group(1) if key else "unknown",
                    flush=True,
                )
                return INVALID_LINK, 400, headers

            app.logger.warning(
                'Employee invitation acceptance failed (database error %s)',
                error.errno,
            )
            return 'Unable to accept the invitation. Try again later.', 503, headers
        finally:
            if cursor:
                cursor.close()
            if connection and connection.is_connected():
                if connection.in_transaction:
                    connection.rollback()
                connection.close()
        session.pop('payroll_invite_csrf', None)
        flash('Employee login created. Sign in with your invited email and new password.', 'login_success')
        return redirect(url_for('login'))
