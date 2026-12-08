-- 035_restore_storage_policies.sql
-- Re-create the /apply upload policies from migration 033.
--
-- The 2026-10-18 Sydney -> Singapore cut-over restored the migration history
-- (so 033 is marked applied) but `supabase db dump` excludes the storage
-- schema, so the policies on storage.objects were never created on the new
-- project. Every public resume/photo upload has failed with "new row violates
-- row-level security policy" since then.

DROP POLICY IF EXISTS apply_upload_resumes ON storage.objects;
CREATE POLICY apply_upload_resumes ON storage.objects
    FOR INSERT TO anon, authenticated
    WITH CHECK (
        bucket_id = 'resumes'
        AND (storage.foldername(name))[1] = 'applications'
    );

DROP POLICY IF EXISTS apply_upload_photos ON storage.objects;
CREATE POLICY apply_upload_photos ON storage.objects
    FOR INSERT TO anon, authenticated
    WITH CHECK (
        bucket_id = 'photos'
        AND (storage.foldername(name))[1] = 'candidates'
    );
