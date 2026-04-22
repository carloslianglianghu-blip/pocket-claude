from config.settings import settings


def split_message(text, max_length=None):
    """将长消息拆分为多条，按段落优先拆分"""
    max_length = max_length or settings.max_message_length

    if len(text) <= max_length:
        return [text]

    chunks = []
    while text:
        if len(text) <= max_length:
            chunks.append(text)
            break

        # 优先在换行处拆分
        split_pos = text.rfind("\n", 0, max_length)
        if split_pos <= max_length // 2:
            # 没有合适的换行符，按空格拆
            split_pos = text.rfind(" ", 0, max_length)
        if split_pos <= max_length // 2:
            # 实在找不到，硬切
            split_pos = max_length

        chunks.append(text[:split_pos])
        text = text[split_pos:].lstrip("\n ")

    return chunks
