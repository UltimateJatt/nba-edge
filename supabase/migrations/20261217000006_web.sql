alter table nba.pick_runs add column pool jsonb not null default '[]', add column notes jsonb not null default '{}';
alter table nba.parlays add column mode text generated always as
 (case when kind='boost' then 'real' else 'paper' end) stored;
create table nba.bets (
 id bigint generated always as identity primary key, run_id bigint not null references nba.pick_runs,
 mode text not null default 'real' check(mode='real'), book text not null default 'FanDuel Ontario',
 placed_at timestamptz not null, removed_at timestamptz, stake numeric not null check(stake>0),
 odds int not null check(abs(odds)>=100), detail jsonb not null, result text, net numeric
);
