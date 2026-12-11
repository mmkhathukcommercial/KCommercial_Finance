ALTER TABLE employee_leave_requests
    ADD COLUMN charged_days DECIMAL(7,2) NULL,
    ADD CHECK (charged_days > 0 OR charged_days IS NULL);

CREATE TABLE employee_annual_leave_credits (
    credit_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    employee_id INT NOT NULL,
    days DECIMAL(7,2) NOT NULL,
    credit_reference VARCHAR(60) NOT NULL,
    UNIQUE KEY uq_employee_leave_credit (company_id, employee_id, credit_reference),
    FOREIGN KEY (company_id, employee_id) REFERENCES payroll_employees(company_id, employee_id),
    CHECK (days > 0)
) ENGINE=InnoDB;

ALTER TABLE payroll_run_lines
    ADD COLUMN unpaid_leave_amount DECIMAL(15,2) NOT NULL DEFAULT 0,
    ADD CHECK (
        unpaid_leave_amount >= 0 AND unpaid_leave_amount <= base_pay
        AND base_pay + extra_pay - unpaid_leave_amount > 0
        AND manual_deductions <= base_pay + extra_pay - unpaid_leave_amount
    );
