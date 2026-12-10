CREATE TABLE IF NOT EXISTS vat_review_finalisations (
    draft_id INT PRIMARY KEY,
    company_id INT NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    review_notes JSON NOT NULL,
    finalised_by_user_id INT NOT NULL,
    finalised_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_vat_finalisation_period (company_id, period_start, period_end),
    CONSTRAINT fk_vat_finalisation_draft FOREIGN KEY (draft_id) REFERENCES vat_review_drafts(draft_id),
    CONSTRAINT fk_vat_finalisation_company FOREIGN KEY (company_id) REFERENCES companies(company_id),
    CONSTRAINT fk_vat_finalisation_user FOREIGN KEY (finalised_by_user_id) REFERENCES users(user_id)
) ENGINE=InnoDB;
