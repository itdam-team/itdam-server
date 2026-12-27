-- 11-8 진료 메모를 항목 목록으로, 다음 예약에 "없어요"(NONE) 추가 (11-1~11-6 실행 후. 파일 안에 SET ROLE 포함)
-- questions: ["질문", ...]   memo: [{"text": "메모", "written_at": "처음 저장한 시각"}, ...]
-- 이미 저장된 글은 줄마다 항목 하나로 옮기고, 메모의 작성 시각은 마지막 저장 시각으로 채운다. 한 번만 실행한다.
SET ROLE itdam_owner;
BEGIN;
ALTER TABLE app.visit_summaries
  DROP CONSTRAINT visit_summaries_next_appt_known_check,
  ADD CONSTRAINT visit_summaries_next_appt_known_check CHECK (next_appt_known IN ('KNOWN','UNKNOWN','NONE'));

ALTER TABLE app.appointment_memos
  ADD COLUMN question_items JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(question_items) = 'array'),
  ADD COLUMN memo_items JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(memo_items) = 'array');
-- 표 주인에게도 RLS가 걸려 있으면 UPDATE가 0건이 되므로 옮기는 동안만 푼다.
ALTER TABLE app.appointment_memos NO FORCE ROW LEVEL SECURITY;
UPDATE app.appointment_memos m SET
  question_items = COALESCE((SELECT jsonb_agg(btrim(l, E' \r\t') ORDER BY n)
    FROM regexp_split_to_table(m.questions, E'\n') WITH ORDINALITY t(l, n) WHERE btrim(l, E' \r\t') <> ''), '[]'),
  memo_items = COALESCE((SELECT jsonb_agg(jsonb_build_object('text', btrim(l, E' \r\t'), 'written_at', m.updated_at) ORDER BY n)
    FROM regexp_split_to_table(m.memo, E'\n') WITH ORDINALITY t(l, n) WHERE btrim(l, E' \r\t') <> ''), '[]');
ALTER TABLE app.appointment_memos FORCE ROW LEVEL SECURITY;
ALTER TABLE app.appointment_memos DROP COLUMN questions, DROP COLUMN memo;
ALTER TABLE app.appointment_memos RENAME COLUMN question_items TO questions;
ALTER TABLE app.appointment_memos RENAME COLUMN memo_items TO memo;
COMMIT;
RESET ROLE;
