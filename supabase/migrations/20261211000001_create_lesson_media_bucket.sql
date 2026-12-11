-- Private object storage bucket for video exports, subtitles, and HTML packages.
INSERT INTO storage.buckets (id, name, public)
VALUES ('lesson-media', 'lesson-media', false)
ON CONFLICT (id) DO UPDATE SET public = false;
