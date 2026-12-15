CREATE TABLE public.talent_clients (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 160),
    UNIQUE (id, owner_id)
);
CREATE UNIQUE INDEX talent_clients_name ON public.talent_clients(owner_id, lower(trim(name)));
CREATE TABLE public.talent_roles (
    id uuid PRIMARY KEY,
    client_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    title text NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 160),
    location text NOT NULL CHECK (length(trim(location)) BETWEEN 1 AND 160),
    status text NOT NULL DEFAULT 'Draft' CHECK (status = 'Draft'),
    FOREIGN KEY (client_id,owner_id) REFERENCES public.talent_clients(id,owner_id) ON DELETE CASCADE
);
CREATE INDEX talent_role_list ON public.talent_roles(owner_id,client_id);
ALTER TABLE public.talent_clients ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.talent_roles ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.talent_clients, public.talent_roles FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON public.talent_clients, public.talent_roles TO authenticated;
CREATE POLICY client_read ON public.talent_clients FOR SELECT TO authenticated USING (owner_id = (select auth.uid()));
CREATE POLICY client_create ON public.talent_clients FOR INSERT TO authenticated WITH CHECK (owner_id = (select auth.uid()));
CREATE POLICY role_read ON public.talent_roles FOR SELECT TO authenticated USING (owner_id = (select auth.uid()));
CREATE POLICY role_create ON public.talent_roles FOR INSERT TO authenticated WITH CHECK (owner_id = (select auth.uid()));
