CREATE TABLE notification_clock (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    started timestamptz NOT NULL DEFAULT now(),
    checked timestamptz NOT NULL DEFAULT now()
);
INSERT INTO notification_clock DEFAULT VALUES;

CREATE TABLE notification_bots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text UNIQUE NOT NULL,
    endpoint bytea NOT NULL,
    fingerprint text UNIQUE NOT NULL,
    suffix text NOT NULL,
    enabled boolean NOT NULL,
    topics text[] NOT NULL,
    version int NOT NULL DEFAULT 1,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL UNIQUE,
    topic text NOT NULL,
    title text NOT NULL,
    body text NOT NULL,
    recipient uuid,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX notifications_time_idx ON notifications(created_at DESC,id DESC);
CREATE TABLE notification_reads (
    user_id uuid NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    notice_id uuid NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    PRIMARY KEY(user_id,notice_id)
);
CREATE TABLE notification_outbox (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    bot_id uuid REFERENCES notification_bots(id) ON DELETE SET NULL,
    bot_name text NOT NULL,
    notice_id uuid REFERENCES notifications(id) ON DELETE CASCADE,
    topic text NOT NULL,
    title text NOT NULL,
    state text NOT NULL DEFAULT 'queued',
    attempts int NOT NULL DEFAULT 0,
    next_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    detail text NOT NULL DEFAULT '',
    UNIQUE(bot_id,notice_id)
);
CREATE INDEX notification_queue_idx ON notification_outbox(next_at) WHERE state='queued';
CREATE INDEX notification_history_idx ON notification_outbox(created_at DESC);
CREATE INDEX notification_user_idx ON notifications(recipient,created_at DESC);
