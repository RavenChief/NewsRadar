def hotspot_image(script, index):
    image = (script.get("image") or {}).get("local_path")
    legacy = [
        "images/v6-topic-1.jpg",
        "images/v6-topic-2.jpg",
        "images/v6-topic-3.jpg",
        "images/v6-topic-4.jpg",
        None,
    ]
    return image or legacy[index]
