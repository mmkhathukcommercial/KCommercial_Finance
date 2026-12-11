import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from secrets import compare_digest, token_urlsafe

from flask import flash, redirect, render_template, request, session, url_for
from mysql.connector import Error

CENT = Decimal('0.01')
MAX_MONEY = Decimal('9999999999999.99')


def required_text(form, key, label, limit):
    value = form.get(key, '').strip()
    if not value or len(value) > limit:
        raise ValueError(f'Enter {label} of up to {limit} characters.')
    return value


def business_date(form, key):
    text = form.get(key, '')
    try:
        value = date.fromisoformat(text)
        if value.isoformat() != text or value.year < 1000:
            raise ValueError
    except ValueError:
        raise ValueError('Enter a valid transaction date.') from None
    return value


def issue_value(on_hand, carrying_value, quantity):
    if not 0 < quantity <= on_hand or carrying_value <= 0:
        raise ValueError('There is insufficient stock to issue this invoice line.')
    if quantity == on_hand:
        return carrying_value
    value = (carrying_value * quantity / on_hand).quantize(CENT, rounding=ROUND_HALF_UP)
    if not 0 < value < carrying_value:
        raise ValueError('This stock movement rounds outside the available carrying value.')
    return value


def stock_totals(cursor, company_id, item_id):
    cursor.execute(
        """
        SELECT COALESCE(SUM(quantity_change), 0) AS quantity,
               COALESCE(SUM(value_change), 0) AS value, MAX(movement_date) AS latest_date
        FROM stock_movements WHERE company_id = %s AND stock_item_id = %s
        """,
        (company_id, item_id)
    )
    return cursor.fetchone()


def check_movement_date(cursor, company_id, item_id, movement_date, period_locked):
    totals = stock_totals(cursor, company_id, item_id)
    if totals['latest_date'] and movement_date < totals['latest_date']:
        raise ValueError('Use a date on or after the latest stock movement for this item.')
    if period_locked(cursor, company_id, movement_date):
        raise ValueError('This accounting period is locked. The stock movement was not posted.')
    return totals


def stock_accounts(cursor, company_id, other_code, other_type):
    cursor.execute(
        """
        SELECT account_id, account_code, account_name, account_type
        FROM accounts WHERE company_id = %s AND account_status = 'active'
          AND account_code IN ('1200', %s)
        FOR UPDATE
        """,
        (company_id, other_code)
    )
    accounts = {row['account_code']: row for row in cursor.fetchall()}
    inventory = accounts.get('1200', {})
    other = accounts.get(other_code, {})
    if (inventory.get('account_type') != 'Asset' or other.get('account_type') != other_type
            or (other_code == '2050' and other.get('account_name') != 'Goods Received Not Invoiced')):
        raise ValueError(f'Active accounts 1200 and {other_code} are required to post stock movements.')
    return inventory['account_id'], other['account_id']


def post_stock_journal(cursor, company_id, user_id, entry_date, reference,
                       description, debit_id, credit_id, amount):
    prefix = f'JRN-{entry_date.year}-'
    cursor.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING_INDEX(entry_number, '-', -1) AS UNSIGNED)), 0)
               + 1 AS next_number
        FROM journal_entries WHERE company_id = %s AND entry_number LIKE %s
        """,
        (company_id, f'{prefix}%')
    )
    number = f"{prefix}{int(cursor.fetchone()['next_number']):06d}"
    cursor.execute(
        """
        INSERT INTO journal_entries (company_id, entry_number, reference_number, entry_date,
                                     description, entry_status, created_by_user_id)
        VALUES (%s, %s, %s, %s, %s, 'posted', %s)
        """,
        (company_id, number, reference, entry_date, description, user_id)
    )
    journal_id = cursor.lastrowid
    cursor.executemany(
        """
        INSERT INTO journal_lines (journal_entry_id, account_id, line_description, debit, credit)
        VALUES (%s, %s, %s, %s, %s)
        """,
        [(journal_id, debit_id, description, amount, 0),
         (journal_id, credit_id, description, 0, amount)]
    )
    return journal_id, number


def save_stock_movement(cursor, company_id, item, movement_date, quantity,
                        value, order_id, line_id, journal_id, *, operation_reference=None):
    cursor.execute(
        """
        INSERT INTO stock_movements (
            company_id, stock_item_id, movement_date, quantity_change, value_change,
            purchase_order_id, sales_invoice_line_id, journal_entry_id, operation_reference
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (company_id, item, movement_date, quantity, value, order_id, line_id, journal_id, operation_reference)
    )


def create_purchase_order(cursor, company_id, user_id, form):
    supplier = form.get('supplier_id', type=int)
    item = form.get('stock_item_id', type=int)
    number = required_text(form, 'order_reference', 'a purchase order reference', 50)
    order_date = business_date(form, 'order_date')
    quantity = form.get('quantity', type=int)
    cost_text = required_text(form, 'unit_cost', 'a unit cost', 16)
    if not quantity or not 1 <= quantity <= 1000000 or not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', cost_text):
        raise ValueError('Use a whole positive quantity and a unit cost with up to two decimals.')
    cost = Decimal(cost_text)
    if cost <= 0 or quantity * cost > MAX_MONEY:
        raise ValueError('The purchase total must be positive and within the supported amount.')
    cursor.execute(
        """
        SELECT 1 FROM suppliers AS s INNER JOIN stock_items AS i ON i.company_id = s.company_id
        WHERE s.company_id = %s AND s.supplier_id = %s AND s.supplier_status = 'active'
          AND i.stock_item_id = %s
        """,
        (company_id, supplier, item)
    )
    if not cursor.fetchone():
        raise ValueError('Select an active supplier and stock item for this company.')
    cursor.execute(
        """
        SELECT purchase_order_id FROM purchase_orders WHERE company_id = %s AND order_reference = %s
        """,
        (company_id, number)
    )
    if cursor.fetchone():
        raise ValueError('This purchase order reference has already been used.')
    cursor.execute(
        """
        INSERT INTO purchase_orders (
            company_id, supplier_id, stock_item_id, order_reference, order_date,
            quantity, unit_cost, created_by_user_id
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (company_id, supplier, item, number, order_date, quantity, cost, user_id)
    )
    return f'Purchase order {number} saved.'


def purchase_position(cursor, company_id, order_id):
    cursor.execute(
        """
        SELECT COALESCE(SUM(quantity_change), 0) AS received_quantity,
               COALESCE(SUM(value_change), 0) AS received_value,
               MAX(movement_date) AS last_order_date,
               MIN(stock_movement_id) AS first_movement_id
        FROM stock_movements
        WHERE company_id = %s AND purchase_order_id = %s
        """,
        (company_id, order_id)
    )
    return cursor.fetchone()


def require_unmixed_purchase(cursor, company_id, order, position):
    cursor.execute(
        """
        SELECT 1 FROM stock_movements
        WHERE company_id = %s AND stock_item_id = %s AND stock_movement_id > %s
          AND (purchase_order_id IS NULL OR purchase_order_id <> %s)
        LIMIT 1
        """,
        (company_id, order['stock_item_id'], position['first_movement_id'], order['purchase_order_id'])
    )
    if cursor.fetchone():
        raise ValueError('This item has sales or other purchase movements since the first receipt. '
                         'A return or price change requires a separate correction.')


def receive_or_match_order(cursor, company_id, user_id, form, action, period_locked, post_bill, read_vat):
    order_id = form.get('purchase_order_id', type=int)
    cursor.execute(
        """
        SELECT * FROM purchase_orders WHERE company_id = %s AND purchase_order_id = %s FOR UPDATE
        """,
        (company_id, order_id)
    )
    order = cursor.fetchone()
    if not order:
        raise ValueError('Choose a purchase order for this company.')
    if order['supplier_bill_id']:
        raise ValueError('This purchase order is closed and has a posted bill.')

    position = purchase_position(cursor, company_id, order_id)
    received_quantity = int(position['received_quantity'])
    received_value = position['received_value']
    item = order['stock_item_id']
    inventory, received = stock_accounts(cursor, company_id, '2050', 'Liability')
    if action in {'receive', 'return'}:
        reference = required_text(form, 'operation_reference', 'a receipt or return reference', 50)
        if reference.upper().startswith('ADJ-'):
            raise ValueError('Use a receipt or return reference without the reserved ADJ- prefix.')
        movement_date = business_date(form, 'movement_date')
        if movement_date < order['order_date']:
            raise ValueError('The movement date cannot precede the purchase order date.')
        totals = check_movement_date(cursor, company_id, item, movement_date, period_locked)
        quantity = form.get('movement_quantity', type=int)
        if not quantity or not 1 <= quantity <= 1000000:
            raise ValueError('Use a whole positive quantity of up to 1,000,000.')
        cursor.execute(
            """
            SELECT 1 FROM stock_movements
            WHERE company_id = %s AND purchase_order_id = %s AND operation_reference = %s
            """,
            (company_id, order_id, reference)
        )
        if cursor.fetchone():
            raise ValueError('This receipt or return reference has already been posted.')
        amount = order['unit_cost'] * quantity
        posting_description = f'Goods received for {order["order_reference"]}'
        debit_id, credit_id = inventory, received
        if action == 'receive':
            if quantity > order['quantity'] - received_quantity:
                raise ValueError('The receipt quantity exceeds the outstanding order quantity.')
        else:
            if quantity > received_quantity or quantity > totals['quantity']:
                raise ValueError('The return quantity exceeds the received stock available.')
            require_unmixed_purchase(cursor, company_id, order, position)
            remaining_quantity = totals['quantity'] - quantity
            remaining_value = totals['value'] - amount
            if remaining_value < 0 or (remaining_quantity == 0) != (remaining_value == 0):
                raise ValueError('The return would leave an invalid stock value.')
            posting_description = f'Goods returned for {order["order_reference"]}'
            debit_id, credit_id = received, inventory

        journal_id, journal_number = post_stock_journal(
            cursor, company_id, user_id, movement_date, reference,
            posting_description, debit_id, credit_id, amount
        )
        sign = 1 if action == 'receive' else -1
        save_stock_movement(cursor, company_id, item, movement_date, sign * quantity,
                            sign * amount, order_id, None, journal_id, operation_reference=reference)
        return f'{posting_description}. Journal {journal_number} posted.'

    if received_quantity <= 0 or received_value <= 0:
        raise ValueError('Receive stock before posting the supplier bill.')
    if received_quantity != order['quantity'] and form.get('close_partial_order') != '1':
        raise ValueError('Confirm that the supplier bill should close the unreceived quantity.')
    bill_date = business_date(form, 'bill_date')
    if bill_date < position['last_order_date']:
        raise ValueError('The bill date cannot precede the last goods receipt or return.')

    bill_form = form.copy()
    bill_form['supplier_id'] = str(order['supplier_id'])
    bill_form['expense_id'] = str(received)
    bill_net = received_value
    if form.get('confirm_price_adjustment') == '1':
        gross_text = form.get('amount', '').strip()
        if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', gross_text):
            raise ValueError('Enter a positive bill total with up to two decimals.')
        gross = Decimal(gross_text)
        bill_net = gross - read_vat(form, gross)
        difference = bill_net - received_value
        if difference:
            check_movement_date(cursor, company_id, item, bill_date, period_locked)
            require_unmixed_purchase(cursor, company_id, order, position)
            bill_reference = required_text(form, 'invoice_reference', 'a supplier invoice reference', 100)
            debit_id, credit_id = (inventory, received) if difference > 0 else (received, inventory)
            journal_id, _ = post_stock_journal(
                cursor, company_id, user_id, bill_date, bill_reference,
                f'Purchase price adjustment for {order["order_reference"]}', debit_id, credit_id, abs(difference)
            )
            # A bill closes the order, so it can have only one price adjustment.
            save_stock_movement(cursor, company_id, item, bill_date, 0, difference, order_id, None,
                                journal_id, operation_reference=f'ADJ-{journal_id}')

    journal_number = post_bill(cursor, company_id, user_id, bill_form, received_value=bill_net)
    cursor.execute(
        """
        SELECT supplier_bill_id FROM supplier_bills
        WHERE company_id = %s AND supplier_id = %s AND invoice_reference = %s
        """,
        (company_id, order['supplier_id'], bill_form['invoice_reference'].strip())
    )
    bill_id = cursor.fetchone()['supplier_bill_id']
    cursor.execute(
        """
        UPDATE purchase_orders SET supplier_bill_id = %s
        WHERE company_id = %s AND purchase_order_id = %s
        """,
        (bill_id, company_id, order_id)
    )
    return f'Supplier bill matched and order closed. Journal {journal_number} posted.'


def issue_invoice_stock(cursor, company_id, user_id, form, period_locked):
    line_id = form.get('sales_invoice_line_id', type=int)
    item = form.get('stock_item_id', type=int)
    cursor.execute(
        """
        SELECT si.invoice_number, si.invoice_date, sl.quantity
        FROM sales_invoice_lines AS sl
        INNER JOIN sales_invoices AS si
            ON si.company_id = sl.company_id AND si.sales_invoice_id = sl.sales_invoice_id
        INNER JOIN stock_items AS i ON i.company_id = si.company_id AND i.stock_item_id = %s
        WHERE sl.company_id = %s AND sl.sales_invoice_line_id = %s
          AND si.invoice_status = 'posted' AND si.journal_entry_id IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM stock_movements AS sm
              WHERE sm.company_id = sl.company_id AND sm.sales_invoice_line_id = sl.sales_invoice_line_id
          )
        FOR UPDATE
        """,
        (item, company_id, line_id)
    )
    line = cursor.fetchone()
    if not line or not 0 < line['quantity'] <= 1000000 or line['quantity'] != int(line['quantity']):
        raise ValueError('Select an unissued posted sales line with a whole quantity and a valid stock item.')
    quantity = int(line['quantity'])
    entry_date = line['invoice_date']
    totals = check_movement_date(cursor, company_id, item, entry_date, period_locked)
    cost = issue_value(totals['quantity'], totals['value'], quantity)
    if cost > MAX_MONEY:
        raise ValueError('The cost of this stock issue exceeds the supported journal amount.')
    inventory, cogs = stock_accounts(cursor, company_id, '5000', 'Expense')
    reference = line['invoice_number']
    journal_id, journal_number = post_stock_journal(
        cursor, company_id, user_id, entry_date, reference,
        f'Cost of sale on {reference}', cogs, inventory, cost
    )
    save_stock_movement(cursor, company_id, item, entry_date, -quantity, -cost, None, line_id, journal_id)
    return f'Stock issued and cost of sales posted as {journal_number}.'


def load_inventory(cursor, company_id):
    cursor.execute(
        """
        SELECT i.stock_item_id, i.sku, i.item_name,
               COALESCE(SUM(sm.quantity_change), 0) AS quantity,
               COALESCE(SUM(sm.value_change), 0) AS value
        FROM stock_items AS i
        LEFT JOIN stock_movements AS sm ON sm.company_id = i.company_id AND sm.stock_item_id = i.stock_item_id
        WHERE i.company_id = %s
        GROUP BY i.stock_item_id, i.sku, i.item_name ORDER BY i.sku
        """,
        (company_id,)
    )
    items = cursor.fetchall()
    cursor.execute(
        """
        SELECT po.*, s.supplier_name, i.sku, COALESCE(sm.received_quantity, 0) AS received_quantity,
               COALESCE(sm.received_value, 0) AS received_value, b.journal_entry_id AS bill_journal_id
        FROM purchase_orders AS po
        INNER JOIN suppliers AS s ON s.company_id = po.company_id AND s.supplier_id = po.supplier_id
        INNER JOIN stock_items AS i ON i.company_id = po.company_id AND i.stock_item_id = po.stock_item_id
        LEFT JOIN (
            SELECT company_id, purchase_order_id, SUM(quantity_change) AS received_quantity,
                   SUM(value_change) AS received_value
            FROM stock_movements WHERE company_id = %s AND purchase_order_id IS NOT NULL
            GROUP BY company_id, purchase_order_id
        ) AS sm ON sm.company_id = po.company_id AND sm.purchase_order_id = po.purchase_order_id
        LEFT JOIN supplier_bills AS b ON b.company_id = po.company_id AND b.supplier_bill_id = po.supplier_bill_id
        WHERE po.company_id = %s ORDER BY po.purchase_order_id DESC
        """,
        (company_id, company_id)
    )
    orders = cursor.fetchall()
    cursor.execute(
        """
        SELECT supplier_id, supplier_name FROM suppliers
        WHERE company_id = %s AND supplier_status = 'active' ORDER BY supplier_name
        """,
        (company_id,)
    )
    suppliers = cursor.fetchall()
    cursor.execute(
        """
        SELECT sl.sales_invoice_line_id, si.invoice_number, sl.line_description, sl.quantity
        FROM sales_invoice_lines AS sl
        INNER JOIN sales_invoices AS si
            ON si.company_id = sl.company_id AND si.sales_invoice_id = sl.sales_invoice_id
        WHERE sl.company_id = %s AND si.invoice_status = 'posted' AND si.journal_entry_id IS NOT NULL
          AND sl.quantity > 0 AND sl.quantity <= 1000000 AND sl.quantity = FLOOR(sl.quantity)
          AND NOT EXISTS (
              SELECT 1 FROM stock_movements AS sm
              WHERE sm.company_id = sl.company_id AND sm.sales_invoice_line_id = sl.sales_invoice_line_id
          )
        ORDER BY si.invoice_date DESC, sl.sales_invoice_line_id DESC
        """,
        (company_id,)
    )
    sales_lines = cursor.fetchall()
    cursor.execute(
        """
        SELECT sm.movement_date, sm.quantity_change, sm.value_change,
               sm.journal_entry_id, sm.operation_reference, i.sku,
               COALESCE(po.order_reference, si.invoice_number) AS source_reference
        FROM stock_movements AS sm
        INNER JOIN stock_items AS i ON i.company_id = sm.company_id AND i.stock_item_id = sm.stock_item_id
        LEFT JOIN purchase_orders AS po ON po.company_id = sm.company_id AND po.purchase_order_id = sm.purchase_order_id
        LEFT JOIN sales_invoice_lines AS sl
            ON sl.company_id = sm.company_id AND sl.sales_invoice_line_id = sm.sales_invoice_line_id
        LEFT JOIN sales_invoices AS si
            ON si.company_id = sl.company_id AND si.sales_invoice_id = sl.sales_invoice_id
        WHERE sm.company_id = %s ORDER BY sm.movement_date DESC, sm.stock_movement_id DESC
        """,
        (company_id,)
    )
    return dict(items=items, orders=orders, suppliers=suppliers, sales_lines=sales_lines,
                movements=cursor.fetchall(), total_value=sum((i['value'] for i in items), Decimal('0.00')))


def register_inventory(app, connect, active_company, lock_company, period_locked, post_bill, read_vat):
    @app.route('/business-owner/inventory', methods=['GET', 'POST'])
    def inventory_stock():
        if 'user_id' not in session or session.get('role') != 'Business Owner':
            return redirect(url_for('login'))

        posting = request.method == 'POST'
        page = url_for('inventory_stock')
        if posting:
            expected = session.get('inventory_csrf', '')
            supplied = request.form.get('csrf_token', '')
            if not expected or not compare_digest(expected.encode(), supplied.encode()):
                flash('Refresh the Inventory & Stock page and try again.', 'error')
                return redirect(page)

        connection = None
        cursor = None
        try:
            connection = connect()
            if posting:
                connection.start_transaction(isolation_level='READ COMMITTED')
            cursor = connection.cursor(dictionary=True)
            user_id = session['user_id']
            company = active_company(cursor, user_id)
            if not company:
                flash('No active business account was found.', 'error')
                return redirect(url_for('business_owner_dashboard'))
            company_id = company['company_id']
            if not posting:
                if 'inventory_csrf' not in session:
                    session['inventory_csrf'] = token_urlsafe(32)
                return render_template(
                    'inventory_stock.html', company=company, today=date.today().isoformat(),
                    csrf_token=session['inventory_csrf'], **load_inventory(cursor, company_id)
                )

            if not lock_company(cursor, company_id):
                raise ValueError('Business account not found.')
            form = request.form
            action = form.get('action')
            if action == 'add_item':
                sku = required_text(form, 'sku', 'a SKU', 50)
                name = required_text(form, 'item_name', 'an item name', 150)
                cursor.execute('SELECT stock_item_id FROM stock_items WHERE company_id = %s AND sku = %s',
                               (company_id, sku))
                if cursor.fetchone():
                    raise ValueError('This SKU already exists.')
                cursor.execute('INSERT INTO stock_items (company_id, sku, item_name) VALUES (%s, %s, %s)',
                               (company_id, sku, name))
                message = f'Stock item {sku} added.'
            elif action == 'create_order':
                message = create_purchase_order(cursor, company_id, user_id, form)
            elif action in {'receive', 'return', 'match_bill'}:
                message = receive_or_match_order(
                    cursor, company_id, user_id, form, action, period_locked, post_bill, read_vat
                )
            elif action == 'issue':
                message = issue_invoice_stock(cursor, company_id, user_id, form, period_locked)
            else:
                raise ValueError('Choose a stock action.')

            cursor.execute(
                """
                INSERT INTO audit_logs (user_id, company_id, action, description)
                VALUES (%s, %s, %s, %s)
                """,
                (user_id, company_id, f'inventory_{action}', message)
            )
            connection.commit()
            flash(message, 'success')
        except ValueError as error:
            flash(str(error), 'error')
        except Error:
            app.logger.exception('Inventory operation failed')
            flash('Unable to process the inventory operation.', 'error')
            return redirect(url_for('business_owner_dashboard'))
        finally:
            if cursor:
                cursor.close()
            if connection and connection.is_connected():
                if connection.in_transaction:
                    connection.rollback()
                connection.close()
        return redirect(page)
