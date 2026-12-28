-- Opening prices only: the first price each book posted, not the price near tip-off.
create table nba.opening_props (
    game_id bigint not null references nba.games, player_id bigint not null, vendor text not null,
    prop_type text not null, market_type text not null, line numeric not null,
    over_odds int, under_odds int, milestone_odds int, opened_at timestamptz,
    primary key (game_id, player_id, vendor, prop_type, market_type, line)
);
create table nba.opening_game_odds (
    game_id bigint not null references nba.games, vendor text not null,
    spread_home_line numeric, spread_home_odds int, spread_away_line numeric, spread_away_odds int,
    ml_home_odds int, ml_away_odds int, total_line numeric, total_over_odds int, total_under_odds int,
    opened_at timestamptz, primary key (game_id, vendor)
);
create table nba.openings_done (game_id bigint primary key references nba.games, props int not null);
