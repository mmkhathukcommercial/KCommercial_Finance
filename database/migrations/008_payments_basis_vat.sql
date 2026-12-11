CREATE TABLE IF NOT EXISTS vat_cash_recognitions (
    recognition_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    document_journal_id INT NOT NULL,
    payment_journal_id INT NOT NULL,
    vat_journal_id INT NULL,
    gross_amount DECIMAL(15,2) NOT NULL,
    vat_amount DECIMAL(15,2) NOT NULL,
    UNIQUE KEY uq_vat_cash_journal (company_id, vat_journal_id),
    KEY idx_vat_cash_document (company_id, document_journal_id),
    CONSTRAINT fk_vat_cash_document FOREIGN KEY (company_id, document_journal_id)
        REFERENCES journal_entries(company_id, journal_entry_id),
    CONSTRAINT fk_vat_cash_payment FOREIGN KEY (company_id, payment_journal_id)
        REFERENCES journal_entries(company_id, journal_entry_id),
    CONSTRAINT fk_vat_cash_journal FOREIGN KEY (company_id, vat_journal_id)
        REFERENCES journal_entries(company_id, journal_entry_id)
) ENGINE=InnoDB;

INSERT IGNORE INTO accounts (
    company_id, account_code, account_name, account_type, account_subtype, is_system_account
)
SELECT company_id, '1310', 'Deferred VAT Input', 'Asset', 'Current Asset', TRUE FROM companies;

INSERT IGNORE INTO accounts (
    company_id, account_code, account_name, account_type, account_subtype, is_system_account
)
SELECT company_id, '2110', 'Deferred VAT Output', 'Liability', 'Current Liability', TRUE FROM companies;

ALTER TABLE customer_allocations
    ADD COLUMN submission_key VARCHAR(43) NULL,
    ADD UNIQUE KEY uq_customer_allocation_submission (company_id, submission_key);
