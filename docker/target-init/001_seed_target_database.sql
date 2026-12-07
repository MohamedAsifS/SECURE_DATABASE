DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        CREATE ROLE ai_readonly LOGIN PASSWORD 'readonly_pass';
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS customers (
    id SERIAL PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id SERIAL PRIMARY KEY,
    customer_id INT NOT NULL REFERENCES customers(id),
    total_cents INT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

INSERT INTO customers (full_name, email) VALUES
    ('Alice Johnson', 'alice@example.com'),
    ('Bob Smith', 'bob@example.com')
ON CONFLICT (email) DO NOTHING;

INSERT INTO orders (customer_id, total_cents)
SELECT 1, 4900
WHERE NOT EXISTS (SELECT 1 FROM orders);

INSERT INTO orders (customer_id, total_cents)
SELECT 1, 12500
WHERE (SELECT COUNT(*) FROM orders) = 1;

INSERT INTO orders (customer_id, total_cents)
SELECT 2, 3200
WHERE (SELECT COUNT(*) FROM orders) = 2;

DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO ai_readonly', current_database());
END
$$;

GRANT USAGE ON SCHEMA public TO ai_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ai_readonly;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ai_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO ai_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO ai_readonly;
