"""RAG content ingestion pipeline: builds rich documents, batch-embeds with one model, and stores in pgvector."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ...models import ContentEmbedding, Creator, Post, SocialAccount
from ...services.youtube import fetch_video_comments
from .chunker import chunk_text
from .embeddings import embed_texts_strict


def _build_post_document(post: Post, platform: str) -> str:
    """Build a rich semantic document from post text fields (metrics stay in metadata_json)."""
    parts = [
        f"Platform: {platform}.",
        f"Content Type: {post.content_type or 'video'}.",
        f"Title: {post.caption or 'Untitled'}.",
    ]
    if post.description:
        parts.append(f"Description: {post.description}.")
    if post.hashtags:
        parts.append(f"Tags: {post.hashtags}.")
    if post.transcript:
        parts.append(f"Transcript: {post.transcript}.")
    return " ".join(parts)


def index_creator_content(db: Session, user_id: int) -> tuple[int, str]:
    """Ingest all posts + transcripts + top YouTube comments into pgvector using one consistent embedding model.

    Returns (indexed_chunk_count, embedding_model_used).
    Raises EmbeddingProviderError if the configured embedding provider fails (leaving prior index intact).
    """
    creator = db.scalar(select(Creator).where(Creator.user_id == user_id))
    if not creator:
        return 0, "none"

    accounts = db.scalars(
        select(SocialAccount).where(SocialAccount.creator_id == creator.creator_id)
    ).all()
    if not accounts:
        return 0, "none"

    acc_map = {a.account_id: a for a in accounts}
    posts = db.scalars(
        select(Post).where(Post.account_id.in_(list(acc_map.keys())))
    ).all()
    if not posts:
        db.execute(delete(ContentEmbedding).where(ContentEmbedding.user_id == user_id))
        db.commit()
        return 0, "none"

    yt_posts = [
        p for p in posts
        if acc_map.get(p.account_id) and acc_map[p.account_id].platform.lower() == "youtube"
    ]
    yt_posts.sort(key=lambda p: p.analytics.views if p.analytics else 0, reverse=True)
    comment_target_ids = {p.post_id for p in yt_posts[:5]}

    pending_items: list[dict] = []
    for post in posts:
        acc = acc_map.get(post.account_id)
        platform = acc.platform.capitalize() if acc else "Unknown"
        a = post.analytics
        views = a.views if a else 0
        eng = a.engagement_rate if a else 0.0
        base_meta = {
            "post_id": post.post_id,
            "title": post.caption or "Untitled",
            "platform": platform,
            "content_type": post.content_type or "video",
            "views": views,
            "likes": a.likes if a else 0,
            "comments": a.comments if a else 0,
            "shares": a.shares if a else 0,
            "engagement_rate": eng,
        }

        doc = _build_post_document(post, platform)
        for chunk in chunk_text(doc, chunk_size=600, overlap=80):
            pending_items.append(
                {
                    "post_id": post.post_id,
                    "chunk_text": chunk,
                    "metadata_json": {**base_meta, "chunk_type": "post"},
                }
            )

        if post.post_id in comment_target_ids and acc is not None:
            comments = fetch_video_comments(
                post.platform_post_id,
                max_results=12,
                is_live=bool(acc.is_live),
            )
            if comments:
                comment_doc = (
                    f"Audience comments on {platform} {post.content_type or 'video'} "
                    f"'{post.caption or 'Untitled'}': " + " | ".join(comments)
                )
                for chunk in chunk_text(comment_doc, chunk_size=600, overlap=80):
                    pending_items.append(
                        {
                            "post_id": post.post_id,
                            "chunk_text": chunk,
                            "metadata_json": {**base_meta, "chunk_type": "comments"},
                        }
                    )

    # Batch-embed all chunks strictly before touching existing rows so failures never leave partial/mixed indexes
    vectors, model_name = embed_texts_strict([item["chunk_text"] for item in pending_items])

    db.execute(delete(ContentEmbedding).where(ContentEmbedding.user_id == user_id))
    for item, vec in zip(pending_items, vectors):
        db.add(
            ContentEmbedding(
                user_id=user_id,
                post_id=item["post_id"],
                chunk_text=item["chunk_text"],
                metadata_json=item["metadata_json"],
                embedding_model=model_name,
                embedding=vec,
            )
        )

    db.commit()
    return len(pending_items), model_name
