CREATE TABLE IF NOT EXISTS vat_review_drafts (
    draft_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    snapshot_hash CHAR(64) NOT NULL,
    snapshot JSON NOT NULL,
    created_by_user_id INT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_vat_draft_snapshot (company_id, snapshot_hash),
    CONSTRAINT chk_vat_draft_dates CHECK (period_start <= period_end),
    CONSTRAINT fk_vat_draft_company FOREIGN KEY (company_id) REFERENCES companies(company_id),
    CONSTRAINT fk_vat_draft_user FOREIGN KEY (created_by_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;
