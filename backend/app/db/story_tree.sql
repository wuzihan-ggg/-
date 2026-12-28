-- Additive story workspace. The original sixteen tables remain unchanged.
CREATE TABLE story_trees (
    project_id TEXT PRIMARY KEY REFERENCES projects(id),
    outline TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE story_nodes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES story_trees(project_id),
    parent_id TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('arc','story','daily')),
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    plot TEXT NOT NULL DEFAULT '',
    characters TEXT NOT NULL DEFAULT '',
    environment TEXT NOT NULL DEFAULT '',
    equipment TEXT NOT NULL DEFAULT '',
    skills TEXT NOT NULL DEFAULT '',
    cultivation TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    target_words INTEGER NOT NULL DEFAULT 1000,
    draft_text TEXT NOT NULL DEFAULT '',
    is_locked INTEGER NOT NULL DEFAULT 0 CHECK (is_locked IN (0,1)),
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    UNIQUE(project_id,id),
    FOREIGN KEY(project_id,parent_id) REFERENCES story_nodes(project_id,id),
    CHECK (parent_id IS NULL OR parent_id != id),
    CHECK ((kind='arc' AND parent_id IS NULL) OR kind='daily' OR (kind='story' AND parent_id IS NOT NULL))
);
CREATE INDEX story_siblings ON story_nodes(project_id,parent_id,position);

CREATE TABLE story_versions (
    id INTEGER PRIMARY KEY,
    node_id TEXT NOT NULL REFERENCES story_nodes(id),
    draft_text TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE INDEX story_history ON story_versions(node_id,id);

CREATE TABLE story_placements (
    node_id TEXT NOT NULL REFERENCES story_nodes(id),
    chapter_id TEXT NOT NULL REFERENCES chapters(id),
    draft_digest TEXT NOT NULL,
    placed_at TEXT NOT NULL,
    PRIMARY KEY(node_id,chapter_id,draft_digest)
);
