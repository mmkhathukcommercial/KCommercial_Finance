CREATE TABLE IF NOT EXISTS payroll_payments (
    payment_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    run_id INT NOT NULL,
    bank_account_id INT NOT NULL,
    payment_date DATE NOT NULL,
    payment_reference VARCHAR(100) NOT NULL,
    amount DECIMAL(15,2) NOT NULL,
    journal_entry_id INT NOT NULL,
    UNIQUE KEY uq_payroll_bank_reference (company_id, bank_account_id, payment_reference),
    UNIQUE KEY uq_payroll_payment_journal (journal_entry_id),
    FOREIGN KEY (company_id, run_id) REFERENCES payroll_ledger_postings(company_id, run_id),
    FOREIGN KEY (bank_account_id) REFERENCES company_bank_accounts(bank_account_id),
    FOREIGN KEY (journal_entry_id) REFERENCES journal_entries(journal_entry_id),
    CHECK (amount > 0)
) ENGINE=InnoDB;

INSERT IGNORE INTO permissions (permission_name, description)
VALUES ('record_payroll_payments', 'Record and view bank payments against posted payroll runs');

INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles AS r JOIN permissions AS p ON p.permission_name = 'record_payroll_payments'
WHERE r.role_name = 'Business Owner';
