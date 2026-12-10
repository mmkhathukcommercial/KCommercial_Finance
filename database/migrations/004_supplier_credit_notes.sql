-- Run in the KCF database after 003_supplier_payments.sql.
CREATE TABLE IF NOT EXISTS supplier_credit_notes (
    supplier_credit_note_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    supplier_bill_id INT NOT NULL,
    credit_reference VARCHAR(100) NOT NULL,
    credit_date DATE NOT NULL,
    reason VARCHAR(120) NOT NULL,
    amount DECIMAL(15,2) NOT NULL,
    journal_entry_id INT NOT NULL,
    created_by_user_id INT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_supplier_credit_reference (company_id, supplier_bill_id, credit_reference),
    UNIQUE KEY uq_supplier_credit_journal (company_id, journal_entry_id),
    CONSTRAINT chk_supplier_credit_amount CHECK (amount > 0),
    CONSTRAINT fk_supplier_credit_bill FOREIGN KEY (supplier_bill_id)
        REFERENCES supplier_bills(supplier_bill_id),
    CONSTRAINT fk_supplier_credit_journal FOREIGN KEY (company_id, journal_entry_id)
        REFERENCES journal_entries(company_id, journal_entry_id),
    CONSTRAINT fk_supplier_credit_user FOREIGN KEY (created_by_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;
