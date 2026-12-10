-- Run in the selected KCF database.
CREATE TABLE IF NOT EXISTS accounting_period_locks (
    company_id INT NOT NULL,
    period_start DATE NOT NULL,
    locked_by_user_id INT NOT NULL,
    locked_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (company_id, period_start),
    CONSTRAINT fk_period_lock_company
        FOREIGN KEY (company_id) REFERENCES companies(company_id),
    CONSTRAINT fk_period_lock_user
        FOREIGN KEY (locked_by_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;
