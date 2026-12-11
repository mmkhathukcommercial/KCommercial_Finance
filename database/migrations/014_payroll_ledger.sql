CREATE TABLE IF NOT EXISTS payroll_ledger_postings (
    company_id INT NOT NULL,
    run_id INT NOT NULL,
    journal_entry_id INT NOT NULL,
    PRIMARY KEY (company_id, run_id),
    UNIQUE KEY uq_payroll_ledger_journal (journal_entry_id),
    FOREIGN KEY (company_id, run_id) REFERENCES payroll_runs(company_id, run_id),
    FOREIGN KEY (journal_entry_id) REFERENCES journal_entries(journal_entry_id)
) ENGINE=InnoDB;

INSERT IGNORE INTO accounts (
    company_id, account_code, account_name, account_type, account_subtype, is_system_account
)
SELECT company_id, '2550', 'Net Wages Payable', 'Liability', 'Current Liability', TRUE
FROM companies;

INSERT IGNORE INTO accounts (
    company_id, account_code, account_name, account_type, account_subtype, is_system_account
)
SELECT company_id, '2560', 'Manual Payroll Deductions Payable', 'Liability', 'Current Liability', TRUE
FROM companies;

INSERT IGNORE INTO permissions (permission_name, description)
VALUES ('post_payroll_to_ledger', 'Post finalised test payroll totals to the General Ledger');

INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles AS r JOIN permissions AS p ON p.permission_name = 'post_payroll_to_ledger'
WHERE r.role_name = 'Business Owner';
