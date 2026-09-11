"""Persist embedding provenance and exact identity centroid sums.

Revision ID: 20260911_12
Revises: 20260911_11
"""

import math

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "20260911_12"
down_revision = "20260911_11"
branch_labels = None
depends_on = None

LEGACY_EMBEDDER_VERSION = "adaface-ir101-ms1mv2-v1"


def backfill_detection_vectors(connection) -> None:
    detections = sa.table(
        "face_detections", sa.column("id"), sa.column("embedding"), sa.column("embedding_vector", Vector(512))
    )
    rows = connection.execute(
        sa.select(detections.c.id, detections.c.embedding).where(detections.c.embedding_vector.is_(None))
    )
    statement = (
        detections.update()
        .where(detections.c.id == sa.bindparam("detection_id"))
        .values(embedding_vector=sa.bindparam("vector"))
    )
    batch = []
    for detection_id, embedding in rows:
        if (
            not isinstance(embedding, list)
            or len(embedding) != 512
            or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in embedding)
        ):
            continue
        norm = math.hypot(*embedding)
        if not norm or not math.isfinite(norm):
            continue
        batch.append({"detection_id": detection_id, "vector": [value / norm for value in embedding]})
        if len(batch) == 1000:
            connection.execute(statement, batch)
            batch = []
    if batch:
        connection.execute(statement, batch)


def upgrade() -> None:
    connection = op.get_bind()
    face_columns = {column["name"] for column in sa.inspect(connection).get_columns("unique_faces")}
    if "centroid_sum" not in face_columns:
        op.add_column("unique_faces", sa.Column("centroid_sum", sa.JSON(), nullable=True))
    detection_columns = {column["name"] for column in sa.inspect(connection).get_columns("face_detections")}
    if "embedding_model_version" not in detection_columns:
        op.add_column("face_detections", sa.Column("embedding_model_version", sa.String(80), nullable=True))
    for table in ("unique_faces", "face_enrollments", "face_matches"):
        connection.execute(
            sa.text(
                f"UPDATE {table} SET model_version = :legacy "
                "WHERE model_version = '1' AND model_name = 'adaface-ir101-ms1mv2'"
            ),
            {"legacy": LEGACY_EMBEDDER_VERSION},
        )
    connection.execute(
        sa.text(
            "UPDATE face_detections AS detection SET embedding_model_version = COALESCE("
            "(SELECT cluster.model_version FROM unique_faces AS cluster WHERE cluster.id = detection.unique_face_id), "
            "(SELECT match.model_version FROM face_matches AS match WHERE match.detection_id = detection.id), "
            ":legacy) WHERE embedding_model_version IS NULL"
        ),
        {"legacy": LEGACY_EMBEDDER_VERSION},
    )
    op.alter_column("face_detections", "embedding_model_version", nullable=False)
    indexes = {index["name"] for index in sa.inspect(connection).get_indexes("face_detections")}
    if "ix_face_detections_event_embedding_model" not in indexes:
        op.create_index(
            "ix_face_detections_event_embedding_model", "face_detections", ["event_id", "embedding_model_version"]
        )
    backfill_detection_vectors(connection)


def downgrade() -> None:
    op.drop_index("ix_face_detections_event_embedding_model", table_name="face_detections")
    op.drop_column("face_detections", "embedding_model_version")
    op.drop_column("unique_faces", "centroid_sum")
