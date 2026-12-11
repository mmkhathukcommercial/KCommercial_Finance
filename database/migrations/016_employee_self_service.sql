CREATE TABLE IF NOT EXISTS employee_leave_requests (
    leave_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    employee_id INT NOT NULL,
    requested_by_user_id INT NOT NULL,
    leave_type ENUM('annual', 'unpaid', 'other') NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    request_status ENUM('pending', 'approved', 'declined', 'cancelled') NOT NULL DEFAULT 'pending',
    reviewed_by_user_id INT NULL,
    decided_at DATETIME NULL,
    INDEX idx_employee_leave_dates (company_id, employee_id, start_date, end_date),
    FOREIGN KEY (company_id, employee_id) REFERENCES payroll_employees(company_id, employee_id),
    FOREIGN KEY (requested_by_user_id) REFERENCES users(user_id),
    FOREIGN KEY (reviewed_by_user_id) REFERENCES users(user_id),
    CHECK (end_date >= start_date)
) ENGINE=InnoDB;

INSERT IGNORE INTO permissions (permission_name, description)
VALUES ('review_leave_requests', 'View and review employee leave requests in the company');

INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles AS r JOIN permissions AS p ON p.permission_name = 'review_leave_requests'
WHERE r.role_name = 'Business Owner';
