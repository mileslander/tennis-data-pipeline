PRAGMA user_version = 4;

create table ATPMatches
    (tourney_id         integer,
     match_num          integer,
     wid                text,
     wseed              integer,
     wname              text,
     wrank              integer,
     wrank_points       integer,
     lid                text,
     lseed              integer,
     lname              text,
     lrank              integer,
     lrank_points       integer,
     score              text,
     best_of            integer,
     round              text,
     minutes            integer,
     w_ace              integer,
     w_df               integer,
     w_svpt             integer,
     w_1stIn            integer,
     w_1stWon           integer,
     w_2ndWon           integer,
     w_SvGms            integer,
     w_bpSaved          integer,
     w_bpFaced          integer,
     l_ace              integer,
     l_df               integer,
     l_svpt             integer,
     l_1stIn            integer,
     l_1stWon           integer,
     l_2ndWon           integer,
     l_SvGms            integer,
     l_bpSaved          integer,
     l_bpFaced          integer,
     primary key(tourney_id, match_num),
     foreign key (wid) references Players(pid),
     foreign key (lid) references Players(pid),
     foreign key (tourney_id) references Tournaments(tid)
);

create index idx_atp_wid   on ATPMatches(wid);
create index idx_atp_lid   on ATPMatches(lid);
create index idx_atp_wname on ATPMatches(wname);
create index idx_atp_lname on ATPMatches(lname);

create table WTAMatches
    (tourney_id         integer,
     match_num          integer,
     wid                text,
     wseed              integer,
     wname              text,
     wrank              integer,
     wrank_points       integer,
     lid                text,
     lseed              integer,
     lname              text,
     lrank              integer,
     lrank_points       integer,
     score              text,
     best_of            integer,
     round              text,
     minutes            integer,
     w_ace              integer,
     w_df               integer,
     w_svpt             integer,
     w_1stIn            integer,
     w_1stWon           integer,
     w_2ndWon           integer,
     w_SvGms            integer,
     w_bpSaved          integer,
     w_bpFaced          integer,
     l_ace              integer,
     l_df               integer,
     l_svpt             integer,
     l_1stIn            integer,
     l_1stWon           integer,
     l_2ndWon           integer,
     l_SvGms            integer,
     l_bpSaved          integer,
     l_bpFaced          integer,
     primary key(tourney_id, match_num),
     foreign key (wid) references Players(pid),
     foreign key (lid) references Players(pid),
     foreign key (tourney_id) references Tournaments(tid)
);

create index idx_wta_wid   on WTAMatches(wid);
create index idx_wta_lid   on WTAMatches(lid);
create index idx_wta_wname on WTAMatches(wname);
create index idx_wta_lname on WTAMatches(lname);

create table Tournaments
    (tid            integer,
     tour           text,
     name           text,
     surface        text,
     draw_size      text,
     tourney_level  text,
     indoor         boolean,
     date           date,
     primary key (tid, tour)
);

create table Players
    (pid            text,
     name           text,
     birthdate      text,
     height         integer,
     turned_pro      integer,
     birthplace     text,
     coaches        text,
     dominant_hand   text,
     backhand       text,
     nationality    text,
     primary key(pid)
);

create table Rankings
    (pid            text,
     rank           integer,
     points         integer,
     date           date,
     primary key(pid, date)
);

create index idx_rankings_date on Rankings(date);

-- Links each Sackmann player ID to one pid. Players that TML does not have
-- use pid 'S' || sackmann_id.
create table PlayerIds
    (sackmann_id    text primary key,
     pid            text not null,
     method         text,
     foreign key (pid) references Players(pid)
);

create index idx_playerids_pid on PlayerIds(pid);

create table Metadata
    (built_at           text,
     schema_version     text,
     last_tournament_date    text
);

create table TableCounts
    (table_name  text primary key,
     row_count   integer
);
