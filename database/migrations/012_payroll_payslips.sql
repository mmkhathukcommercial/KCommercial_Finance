ALTER TABLE payroll_runs
    MODIFY run_status ENUM('draft', 'reviewed', 'finalised') NOT NULL DEFAULT 'draft',
    ADD COLUMN finalised_by_user_id INT NULL,
    ADD COLUMN finalised_at DATETIME NULL,
    ADD CONSTRAINT fk_payroll_finaliser FOREIGN KEY (finalised_by_user_id) REFERENCES users(user_id);

CREATE TABLE payroll_employee_accounts (
    company_id INT NOT NULL,
    employee_id INT NOT NULL,
    user_id INT NOT NULL,
    PRIMARY KEY (company_id, employee_id),
    UNIQUE KEY uq_payroll_company_login (company_id, user_id),
    FOREIGN KEY (company_id, employee_id) REFERENCES payroll_employees(company_id, employee_id),
    FOREIGN KEY (user_id, company_id) REFERENCES company_users(user_id, company_id)
) ENGINE=InnoDB;

CREATE TABLE payroll_payslips (
    payslip_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    run_id INT NOT NULL,
    employee_id INT NOT NULL,
    published_user_id INT NULL,
    UNIQUE KEY uq_payroll_payslip_line (company_id, run_id, employee_id),
    KEY idx_payroll_payslip_user (published_user_id, company_id),
    FOREIGN KEY (company_id, run_id, employee_id)
        REFERENCES payroll_run_lines(company_id, run_id, employee_id),
    FOREIGN KEY (published_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;

INSERT IGNORE INTO permissions (permission_name, description) VALUES
    ('link_payroll_employee_account', 'Link a payroll employee to an active employee login'),
    ('finalise_payroll_run', 'Finalise a reviewed draft and publish its payslips');

INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles AS r JOIN permissions AS p
    ON p.permission_name IN ('link_payroll_employee_account', 'finalise_payroll_run')
WHERE r.role_name = 'Business Owner';
