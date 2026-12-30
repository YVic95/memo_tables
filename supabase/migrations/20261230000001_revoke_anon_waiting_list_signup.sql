-- Cut over signup writes to the waitlist Edge Functions.
--
-- Apply only after both functions are deployed and the brochure form and
-- /waitlist/confirm page call their function URLs. service_role EXECUTE is
-- intentionally unchanged for the Edge Functions.
REVOKE ALL ON FUNCTION public.signup_waiting_list_entry(text, text, text, text)
    FROM anon;
