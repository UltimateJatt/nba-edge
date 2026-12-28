create table nba.player_aliases (
    provider text not null,
    name text not null,
    player_id bigint not null references nba.players,
    note text not null,
    primary key (provider, name)
);
alter table nba.report_entries add column match_method text;
create index report_entries_backfill on nba.report_entries (report_id, player_name);
create index games_by_date on nba.games (game_date);
