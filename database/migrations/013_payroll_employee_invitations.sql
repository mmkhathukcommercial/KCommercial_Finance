CREATE TABLE IF NOT EXISTS payroll_employee_invitations (
    invitation_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    employee_id INT NOT NULL,
    email VARCHAR(150) NOT NULL,
    token_hash CHAR(64) NOT NULL UNIQUE,
    invited_by_user_id INT NOT NULL,
    expires_at DATETIME NOT NULL,
    used_at DATETIME NULL,
    revoked_at DATETIME NULL,
    INDEX idx_payroll_invite_employee (company_id, employee_id),
    FOREIGN KEY (company_id, employee_id) REFERENCES payroll_employees(company_id, employee_id),
    FOREIGN KEY (invited_by_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;

INSERT IGNORE INTO roles (role_name) VALUES ('Employee');
INSERT IGNORE INTO permissions (permission_name, description)
VALUES ('invite_employees', 'Invite employees to a company');

INSERT IGNORE INTO role_permissions (role_id, permission_id)
SELECT r.role_id, p.permission_id
FROM roles AS r JOIN permissions AS p ON p.permission_name = 'invite_employees'
WHERE r.role_name = 'Business Owner';
