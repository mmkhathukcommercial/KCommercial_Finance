CREATE TABLE IF NOT EXISTS payroll_employees (
    employee_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    employee_number VARCHAR(30) NOT NULL,
    employee_name VARCHAR(150) NOT NULL,
    start_date DATE NOT NULL,
    base_pay DECIMAL(15,2) NOT NULL,
    UNIQUE KEY uq_payroll_employee_company_id (company_id, employee_id),
    UNIQUE KEY uq_payroll_employee_number (company_id, employee_number),
    FOREIGN KEY (company_id) REFERENCES companies(company_id),
    CHECK (base_pay > 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS payroll_runs (
    run_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    run_status ENUM('draft', 'reviewed') NOT NULL DEFAULT 'draft',
    reviewed_by_user_id INT NULL,
    reviewed_at DATETIME NULL,
    UNIQUE KEY uq_payroll_run_company_id (company_id, run_id),
    UNIQUE KEY uq_payroll_run_period (company_id, period_start, period_end),
    FOREIGN KEY (company_id) REFERENCES companies(company_id),
    FOREIGN KEY (reviewed_by_user_id) REFERENCES users(user_id),
    CHECK (period_start <= period_end)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS payroll_run_lines (
    company_id INT NOT NULL,
    run_id INT NOT NULL,
    employee_id INT NOT NULL,
    employee_number VARCHAR(30) NOT NULL,
    employee_name VARCHAR(150) NOT NULL,
    base_pay DECIMAL(15,2) NOT NULL,
    extra_pay DECIMAL(15,2) NOT NULL,
    manual_deductions DECIMAL(15,2) NOT NULL,
    PRIMARY KEY (company_id, run_id, employee_id),
    FOREIGN KEY (company_id, run_id) REFERENCES payroll_runs(company_id, run_id),
    FOREIGN KEY (company_id, employee_id) REFERENCES payroll_employees(company_id, employee_id),
    CHECK (base_pay > 0 AND extra_pay >= 0 AND manual_deductions >= 0
           AND manual_deductions <= base_pay + extra_pay)
) ENGINE=InnoDB;

INSERT IGNORE INTO permissions (permission_name, description) VALUES
    ('view_payroll_drafts', 'View payroll rates and draft run amounts'),
    ('edit_payroll_setup', 'Create employee pay profiles and edit future base pay'),
    ('prepare_payroll_drafts', 'Create payroll drafts and edit draft earnings and deductions'),
    ('review_payroll_drafts', 'Mark a payroll draft as reviewed');

INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles AS r JOIN permissions AS p
    ON p.permission_name IN ('view_payroll_drafts', 'edit_payroll_setup', 'prepare_payroll_drafts', 'review_payroll_drafts')
WHERE r.role_name = 'Business Owner';
