PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    genre TEXT,
    logline TEXT,
    world_rules TEXT,
    style_guide TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME
);

CREATE TABLE volumes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    volume_order INTEGER NOT NULL,
    title TEXT NOT NULL,
    outline TEXT,
    status TEXT NOT NULL DEFAULT 'planning'
        CHECK (status IN ('planning', 'writing', 'completed')),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME
);

CREATE TABLE chapters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    volume_id TEXT NOT NULL REFERENCES volumes(id) ON DELETE CASCADE,
    chapter_order INTEGER NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'idea'
        CHECK (status IN ('idea', 'outlined', 'drafting', 'polished', 'published')),
    outline_goal TEXT,
    content TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0,
    is_locked INTEGER NOT NULL DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME
);
CREATE INDEX idx_chapters_project_order ON chapters(project_id, chapter_order) WHERE deleted_at IS NULL;

CREATE TABLE sparks (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    content TEXT NOT NULL,
    tags_json TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'text'
        CHECK (source IN ('text', 'voice')),
    status TEXT NOT NULL DEFAULT 'inbox'
        CHECK (status IN ('inbox', 'promoted', 'archived')),
    promoted_entity_type TEXT,
    promoted_entity_id TEXT,
    client_device_id TEXT,
    client_updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME
);
CREATE INDEX idx_sparks_status ON sparks(project_id, status, created_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX idx_sparks_client_time ON sparks(client_updated_at DESC) WHERE deleted_at IS NULL;

CREATE TABLE plotlines (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    plot_type TEXT NOT NULL DEFAULT 'main'
        CHECK (plot_type IN ('main', 'sub', 'hidden', 'character_arc')),
    description TEXT,
    color_hex TEXT DEFAULT '#3B82F6',
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'resolved')),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME
);

CREATE TABLE locations (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    parent_id TEXT REFERENCES locations(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    atmosphere TEXT,
    spatial_layout TEXT,
    local_rules TEXT,
    is_locked INTEGER NOT NULL DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME
);

CREATE TABLE characters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    role_tier TEXT NOT NULL DEFAULT 'supporting'
        CHECK (role_tier IN ('protagonist', 'main', 'supporting', 'minor')),
    core_persona TEXT,
    speech_style TEXT,
    appearance TEXT,
    faction TEXT,
    is_locked INTEGER NOT NULL DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME
);

CREATE TABLE character_state_logs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    chapter_id TEXT REFERENCES chapters(id) ON DELETE SET NULL,
    life_status TEXT CHECK (life_status IN ('alive', 'injured', 'missing', 'dead', 'sealed')),
    power_level TEXT,
    location_id TEXT REFERENCES locations(id) ON DELETE SET NULL,
    affiliation TEXT,
    condition_note TEXT,
    inventory_delta_json TEXT DEFAULT '{}',
    secrets_delta_json TEXT DEFAULT '{}',
    change_reason TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_char_state_lookup ON character_state_logs(character_id, chapter_id);

CREATE TABLE relationship_events (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_char_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    target_char_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    chapter_id TEXT REFERENCES chapters(id) ON DELETE SET NULL,
    is_bidirectional INTEGER NOT NULL DEFAULT 0,
    surface_relation TEXT NOT NULL,
    true_stance TEXT,
    trust_score INTEGER DEFAULT 0 CHECK (trust_score BETWEEN -100 AND 100),
    trigger_event TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    CHECK (source_char_id != target_char_id)
);
CREATE INDEX idx_rel_pair_lookup ON relationship_events(project_id, source_char_id, target_char_id);

CREATE TABLE foreshadowings (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    plotline_id TEXT REFERENCES plotlines(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    expected_payoff TEXT,
    status TEXT NOT NULL DEFAULT 'planned'
        CHECK (status IN ('planned', 'planted', 'advanced', 'resolved', 'abandoned')),
    planted_chapter_id TEXT REFERENCES chapters(id) ON DELETE SET NULL,
    last_touched_chapter_id TEXT REFERENCES chapters(id) ON DELETE SET NULL,
    resolved_chapter_id TEXT REFERENCES chapters(id) ON DELETE SET NULL,
    target_resolve_hint TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME
);
CREATE INDEX idx_foreshadow_active ON foreshadowings(project_id, status) WHERE deleted_at IS NULL;

CREATE TABLE scenes (
    id TEXT PRIMARY KEY,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    scene_order INTEGER NOT NULL,
    title TEXT NOT NULL,
    location_id TEXT REFERENCES locations(id) ON DELETE SET NULL,
    plotline_id TEXT REFERENCES plotlines(id) ON DELETE SET NULL,
    pov_character_id TEXT REFERENCES characters(id) ON DELETE SET NULL,
    story_time_label TEXT,
    mood_tone TEXT,
    beat_sheet TEXT NOT NULL DEFAULT '',
    target_words INTEGER DEFAULT 1000,
    draft_text TEXT DEFAULT '',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_scenes_chapter ON scenes(chapter_id, scene_order);

CREATE TABLE scene_character_bindings (
    scene_id TEXT NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    presence_type TEXT NOT NULL DEFAULT 'present'
        CHECK (presence_type IN ('present', 'mentioned_only')),
    scene_goal TEXT,
    PRIMARY KEY (scene_id, character_id)
);

CREATE TABLE scene_foreshadowing_bindings (
    scene_id TEXT NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    foreshadowing_id TEXT NOT NULL REFERENCES foreshadowings(id) ON DELETE CASCADE,
    action_type TEXT NOT NULL CHECK (action_type IN ('plant', 'advance', 'resolve')),
    note TEXT,
    PRIMARY KEY (scene_id, foreshadowing_id)
);

CREATE TABLE state_change_proposals (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    proposal_type TEXT NOT NULL
        CHECK (proposal_type IN (
            'chapter_summary', 'char_state', 'relationship',
            'foreshadowing_update', 'new_entity', 'consistency_warning'
        )),
    summary_text TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    evidence_quote TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewed_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_proposals_pending ON state_change_proposals(chapter_id, status);

CREATE TABLE model_routes (
    slot TEXT PRIMARY KEY
        CHECK (slot IN ('drafting', 'auditing', 'summarizing', 'chat')),
    provider_name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    model_name TEXT NOT NULL,
    api_key_env TEXT NOT NULL,
    temperature REAL NOT NULL DEFAULT 0.7,
    max_tokens INTEGER NOT NULL DEFAULT 4096,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE ai_generation_logs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    scene_id TEXT REFERENCES scenes(id) ON DELETE SET NULL,
    slot TEXT NOT NULL,
    model_name TEXT NOT NULL,
    compiled_prompt TEXT NOT NULL,
    output_text TEXT NOT NULL,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
