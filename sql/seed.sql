-- Use the same SHA-256 token format as Benchwork's registration API.
BEGIN;
DO $$
DECLARE
    visitor text;
BEGIN
    FOREACH visitor IN ARRAY ARRAY['first', 'second', 'withdrawn', 'third', 'fourth', 'fifth', 'sixth'] LOOP
        PERFORM public.workshop_action('reserve', encode(sha256(convert_to(visitor, 'UTF8')), 'hex'));
    END LOOP;
    PERFORM public.workshop_action('cancel', encode(sha256(convert_to('withdrawn', 'UTF8')), 'hex'));
END;
$$;
COMMIT;
