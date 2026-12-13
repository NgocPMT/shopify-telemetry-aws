-- migrate:up

UPDATE orders
SET financial_status = UPPER(BTRIM(financial_status))
WHERE financial_status <> UPPER(BTRIM(financial_status));

UPDATE orders
SET fulfillment_status = CASE
    WHEN BTRIM(fulfillment_status) = '' THEN NULL
    WHEN LOWER(BTRIM(fulfillment_status)) = 'partial' THEN 'PARTIALLY_FULFILLED'
    ELSE UPPER(BTRIM(fulfillment_status))
END
WHERE fulfillment_status IS NOT NULL
  AND fulfillment_status IS DISTINCT FROM CASE
      WHEN BTRIM(fulfillment_status) = '' THEN NULL
      WHEN LOWER(BTRIM(fulfillment_status)) = 'partial' THEN 'PARTIALLY_FULFILLED'
      ELSE UPPER(BTRIM(fulfillment_status))
  END;

-- migrate:down

-- Data normalization is non-lossy; original mixed-case REST values are not restored.
SELECT 1;
