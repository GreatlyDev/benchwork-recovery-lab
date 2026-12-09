BEGIN;

CREATE SCHEMA workshop_private;
REVOKE ALL ON SCHEMA workshop_private FROM PUBLIC;

CREATE TABLE workshop_private.registrations (
    queue_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    token_hash text NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz NOT NULL
);

CREATE FUNCTION public.workshop_action(p_action text, p_token_hash text)
RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    capacity CONSTANT integer := 3;
    checked_at timestamptz;
    total bigint;
    queue_position bigint;
    registration jsonb;
BEGIN
    IF p_action IS NULL OR p_action NOT IN ('status', 'reserve', 'cancel') THEN
        RAISE EXCEPTION 'Unknown workshop action' USING ERRCODE = '22023';
    END IF;

    IF (p_token_hash IS NULL AND p_action <> 'status')
        OR (p_token_hash IS NOT NULL AND p_token_hash !~ '^[0-9a-f]{64}$') THEN
        RAISE EXCEPTION 'Invalid registration token hash' USING ERRCODE = '22023';
    END IF;

    IF p_action <> 'status' THEN
        -- This table holds one workshop. Take the writer lock before assigning
        -- a queue number so FIFO follows the order in which signups commit.
        -- Ordinary status reads can still run during a reservation.
        LOCK TABLE workshop_private.registrations IN SHARE ROW EXCLUSIVE MODE;
    END IF;

    -- A writer may have waited for another transaction. Measure expiry only
    -- after acquiring the lock and use the same instant throughout this call.
    checked_at := clock_timestamp();
    IF p_action <> 'status' THEN
        DELETE FROM workshop_private.registrations WHERE expires_at <= checked_at;
        IF p_action = 'reserve' THEN
            INSERT INTO workshop_private.registrations (token_hash, expires_at)
            VALUES (p_token_hash, checked_at + interval '30 minutes')
            ON CONFLICT (token_hash) DO NOTHING;
        ELSE
            DELETE FROM workshop_private.registrations WHERE token_hash = p_token_hash;
        END IF;
    END IF;

    -- The first three active registrations hold the seats. An expiry advances
    -- the queue even if a visitor checks status before the next write.
    SELECT count(*), count(*) FILTER (WHERE r.queue_id <= (
        SELECT mine.queue_id FROM workshop_private.registrations AS mine
        WHERE mine.token_hash = p_token_hash AND mine.expires_at > checked_at
    ))
    INTO total, queue_position
    FROM workshop_private.registrations AS r
    WHERE r.expires_at > checked_at;

    IF queue_position BETWEEN 1 AND capacity THEN
        registration := jsonb_build_object('status', 'confirmed', 'position', NULL);
    ELSIF queue_position > capacity THEN
        registration := jsonb_build_object('status', 'waitlisted', 'position', queue_position - capacity);
    END IF;

    RETURN jsonb_build_object(
        'capacity', capacity,
        'confirmed', least(total, capacity),
        'waiting', greatest(total - capacity, 0),
        'registration', registration
    );
END;
$$;

REVOKE ALL ON FUNCTION public.workshop_action(text, text) FROM PUBLIC;
DO $$
BEGIN
    -- Supabase can apply explicit default grants for these roles in public.
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON FUNCTION public.workshop_action(text, text) FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON FUNCTION public.workshop_action(text, text) FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT EXECUTE ON FUNCTION public.workshop_action(text, text) TO service_role;
    END IF;
END;
$$;

COMMIT;
