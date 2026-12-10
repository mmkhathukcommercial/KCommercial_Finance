-- Run in the KCF database after 002_suppliers_and_bills.sql.
CREATE TABLE IF NOT EXISTS supplier_payments (
    supplier_payment_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    supplier_bill_id INT NOT NULL,
    bank_account_id INT NOT NULL,
    payment_reference VARCHAR(100) NOT NULL,
    payment_date DATE NOT NULL,
    amount DECIMAL(15,2) NOT NULL,
    journal_entry_id INT NOT NULL,
    created_by_user_id INT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_supplier_payment_reference (company_id, bank_account_id, payment_reference),
    UNIQUE KEY uq_supplier_payment_journal (company_id, journal_entry_id),
    KEY idx_supplier_payments_bill (company_id, supplier_bill_id),
    CONSTRAINT chk_supplier_payment_amount CHECK (amount > 0),
    CONSTRAINT fk_supplier_payment_bill FOREIGN KEY (supplier_bill_id)
        REFERENCES supplier_bills(supplier_bill_id),
    CONSTRAINT fk_supplier_payment_bank FOREIGN KEY (bank_account_id)
        REFERENCES company_bank_accounts(bank_account_id),
    CONSTRAINT fk_supplier_payment_journal FOREIGN KEY (company_id, journal_entry_id)
        REFERENCES journal_entries(company_id, journal_entry_id),
    CONSTRAINT fk_supplier_payment_user FOREIGN KEY (created_by_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;
