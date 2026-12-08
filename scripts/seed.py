from app.rag.ingest import rebuild_index

if __name__ == "__main__":
    stats = rebuild_index()
    print(stats)
