create table public.orders (
  id bigint generated always as identity primary key,
  email text not null,
  address text not null,
  phone text,
  total numeric not null,
  created_at timestamptz default now()
);

create table public.products (
  id bigint generated always as identity primary key,
  name text not null,
  price numeric not null
);

alter table public.products enable row level security;
create policy "products are public" on public.products for select using (true);
