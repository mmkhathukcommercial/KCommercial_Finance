CREATE TABLE IF NOT EXISTS stock_items (
    stock_item_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    sku VARCHAR(50) NOT NULL,
    item_name VARCHAR(150) NOT NULL,
    UNIQUE KEY uq_stock_item_company_id (company_id, stock_item_id),
    UNIQUE KEY uq_stock_company_sku (company_id, sku),
    CONSTRAINT fk_stock_item_company FOREIGN KEY (company_id) REFERENCES companies(company_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS purchase_orders (
    purchase_order_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    supplier_id INT NOT NULL,
    stock_item_id INT NOT NULL,
    order_reference VARCHAR(50) NOT NULL,
    order_date DATE NOT NULL,
    quantity INT NOT NULL,
    unit_cost DECIMAL(15,2) NOT NULL,
    supplier_bill_id INT NULL,
    created_by_user_id INT NOT NULL,
    UNIQUE KEY uq_purchase_order_company_id (company_id, purchase_order_id),
    UNIQUE KEY uq_purchase_order_reference (company_id, order_reference),
    UNIQUE KEY uq_purchase_order_bill (supplier_bill_id),
    CONSTRAINT chk_purchase_order_values CHECK (quantity > 0 AND unit_cost > 0),
    CONSTRAINT fk_purchase_order_supplier FOREIGN KEY (company_id, supplier_id)
        REFERENCES suppliers(company_id, supplier_id),
    CONSTRAINT fk_purchase_order_stock FOREIGN KEY (company_id, stock_item_id)
        REFERENCES stock_items(company_id, stock_item_id),
    CONSTRAINT fk_purchase_order_bill FOREIGN KEY (supplier_bill_id) REFERENCES supplier_bills(supplier_bill_id),
    CONSTRAINT fk_purchase_order_user FOREIGN KEY (created_by_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS stock_movements (
    stock_movement_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    stock_item_id INT NOT NULL,
    movement_date DATE NOT NULL,
    quantity_change INT NOT NULL,
    value_change DECIMAL(15,2) NOT NULL,
    purchase_order_id INT NULL,
    sales_invoice_line_id INT NULL,
    journal_entry_id INT NOT NULL,
    UNIQUE KEY uq_stock_move_purchase (company_id, purchase_order_id),
    UNIQUE KEY uq_stock_move_sales_line (company_id, sales_invoice_line_id),
    UNIQUE KEY uq_stock_move_journal (company_id, journal_entry_id),
    KEY idx_stock_move_item_date (company_id, stock_item_id, movement_date),
    CONSTRAINT chk_stock_move_source CHECK (
        (purchase_order_id IS NOT NULL AND sales_invoice_line_id IS NULL
            AND quantity_change > 0 AND value_change > 0)
        OR
        (purchase_order_id IS NULL AND sales_invoice_line_id IS NOT NULL
            AND quantity_change < 0 AND value_change < 0)
    ),
    CONSTRAINT fk_stock_move_item FOREIGN KEY (company_id, stock_item_id)
        REFERENCES stock_items(company_id, stock_item_id),
    CONSTRAINT fk_stock_move_order FOREIGN KEY (company_id, purchase_order_id)
        REFERENCES purchase_orders(company_id, purchase_order_id),
    CONSTRAINT fk_stock_move_sale_line FOREIGN KEY (sales_invoice_line_id)
        REFERENCES sales_invoice_lines(sales_invoice_line_id),
    CONSTRAINT fk_stock_move_journal FOREIGN KEY (company_id, journal_entry_id)
        REFERENCES journal_entries(company_id, journal_entry_id)
) ENGINE=InnoDB;

INSERT IGNORE INTO accounts (
    company_id, account_code, account_name, account_type, account_subtype, is_system_account
)
SELECT company_id, '2050', 'Goods Received Not Invoiced', 'Liability', 'Current Liability', TRUE
FROM companies;
