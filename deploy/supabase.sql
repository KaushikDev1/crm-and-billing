-- Run once on a new project as the role used for migrations.
BEGIN;
CREATE SCHEMA cafe_pos;
REVOKE ALL ON SCHEMA cafe_pos FROM PUBLIC, anon, authenticated, service_role;
COMMIT;
