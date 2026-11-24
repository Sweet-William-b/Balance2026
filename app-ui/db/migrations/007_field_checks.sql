ALTER TABLE weight_set ADD COLUMN calibration_due_on TEXT;
ALTER TABLE balance ADD COLUMN stability_marker TEXT NOT NULL DEFAULT 'unspecified' CHECK (stability_marker IN ('unspecified', 'unit_visible', 'degree_disappears'));
