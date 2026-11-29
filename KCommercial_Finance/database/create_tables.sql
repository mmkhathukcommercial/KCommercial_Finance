USE KCommercial_Finance;

-- users table

CREATE TABLE users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    first_name VARCHAR(100) NOT NULL,
    last_name VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    phone_number VARCHAR(20),
    sa_id_number VARCHAR(255) UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    account_status ENUM(
        'active',
        'inactive',
        'suspended'
    ) DEFAULT 'active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Roles table

CREATE TABLE roles(
    role_id INT AUTO_INCREMENT PRIMARY KEY,
    role_name VARCHAR(100) NOT NULL UNIQUE
);

-- user roles table

CREATE TABLE user_roles(
    userrole_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    role_id INT NOT NULL,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id),

    FOREIGN KEY (role_id)
        REFERENCES roles(role_id),

    UNIQUE (user_id, role_id)

);

-- Insert business roles

INSERT INTO roles (role_name)
VALUES
('Business Owner'),
('Accountant / Bookkeeper'),
('Service Provider'),
('Individual Taxpayer');