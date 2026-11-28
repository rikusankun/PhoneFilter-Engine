#!/usr/bin/env python3
"""Auto tagging for phone records.

Generates profile tags based on record fields for easy filtering and segmentation.
"""

from typing import List


def compute_tags(
    name: str,
    email: str,
    age: int,
    gender: str,
    estimated_value: int,
    estimated_equity: int,
    last_sale_amount: int,
    last_sale_date: str,
    ownership_type: str,
    occupancy_type: str,
    lead_score: int,
    score_band: str,
    line_type: str,
    status: str = "未触达",
) -> List[str]:
    """Compute tags for a phone record.

    Args:
        All record fields

    Returns:
        List of tag strings
    """
    tags = []

    # 高净值：权益 >= 500k
    if estimated_equity >= 500_000:
        tags.append("高净值")

    # 首套房：自住业主且无成交记录
    if (ownership_type == "Owner" and occupancy_type == "Owner"
            and last_sale_amount == 0):
        tags.append("首套房")

    # 空巢老人：年龄 >= 65 且自住
    if age >= 65 and occupancy_type == "Owner":
        tags.append("空巢老人")

    # 有贷潜力：权益 >= 200k 且年龄 30-55
    if estimated_equity >= 200_000 and 30 <= age <= 55:
        tags.append("有贷潜力")

    # 高意向：评分 >= 80 且完整档案
    if lead_score >= 80 and score_band == "优质":
        tags.append("高意向")

    # 已触达：状态不为未触达
    if status and status != "未触达":
        tags.append("已触达")

    # 开客：触达已开客
    if status == "触达已开客":
        tags.append("开客")

    # 高价值手机：手机号且评分 >= 60
    if line_type == "mobile" and lead_score >= 60:
        tags.append("高价值手机")

    # 有姓名
    if name and name.strip():
        tags.append("有姓名")

    # 有邮箱
    if email and email.strip():
        tags.append("有邮箱")

    # 高估值：房产估值 >= 800k
    if estimated_value >= 800_000:
        tags.append("高估值")

    # 活跃期：年龄 30-45
    if 30 <= age <= 45:
        tags.append("活跃期")

    # 临近退休：年龄 55-65
    if 55 <= age <= 65:
        tags.append("临近退休")

    return tags


from typing import List, Sequence


def compute_tags_from_record(record: Sequence, status: str = "未触达") -> List[str]:
    """Compute tags from a database record tuple.

    Args:
        record: Tuple from phone_records (14 fields + status)
        status: Touch status string

    Returns:
        List of tag strings
    """
    # Record indices: phone, name, age, gender, estimated_value, estimated_equity,
    # last_sale_amount, last_sale_date, email, ownership_type, occupancy_type,
    # lead_score, score_band, line_type
    return compute_tags(
        name=record[1] or "",
        email=record[8] or "",
        age=int(record[2] or 0),
        gender=record[3] or "",
        estimated_value=int(record[4] or 0),
        estimated_equity=int(record[5] or 0),
        last_sale_amount=int(record[6] or 0),
        last_sale_date=record[7] or "",
        ownership_type=record[9] or "",
        occupancy_type=record[10] or "",
        lead_score=int(record[11] or 0),
        score_band=record[12] or "",
        line_type=record[13] or "unknown",
        status=status,
    )


# All available tags for UI
ALL_TAGS = [
    "高净值", "首套房", "空巢老人", "有贷潜力", "高意向",
    "已触达", "开客", "高价值手机", "有姓名", "有邮箱",
    "高估值", "活跃期", "临近退休"
]

# Tag categories for grouping
TAG_CATEGORIES = {
    "资质": ["高净值", "首套房", "有贷潜力", "高估值"],
    "意向": ["高意向", "开客", "高价值手机"],
    "触达": ["已触达", "开客"],
    "画像": ["有姓名", "有邮箱", "空巢老人", "活跃期", "临近退休"],
}


if __name__ == "__main__":
    from typing import TypedDict

    class TestCase(TypedDict):
        name: str
        email: str
        age: int
        gender: str
        estimated_value: int
        estimated_equity: int
        last_sale_amount: int
        last_sale_date: str
        ownership_type: str
        occupancy_type: str
        lead_score: int
        score_band: str
        line_type: str
        status: str

    test_cases: list[TestCase] = [
        {
            "name": "John Doe",
            "email": "john@example.com",
            "age": 45,
            "gender": "Male",
            "estimated_value": 500_000,
            "estimated_equity": 600_000,
            "last_sale_amount": 0,
            "last_sale_date": "",
            "ownership_type": "Owner",
            "occupancy_type": "Owner",
            "lead_score": 82,
            "score_band": "优质",
            "line_type": "mobile",
            "status": "未触达",
        },
        {
            "name": "Jane Smith",
            "email": "jane@example.com",
            "age": 70,
            "gender": "Female",
            "estimated_value": 300_000,
            "estimated_equity": 100_000,
            "last_sale_amount": 150_000,
            "last_sale_date": "2015-01-01",
            "ownership_type": "Owner",
            "occupancy_type": "Owner",
            "lead_score": 55,
            "score_band": "一般",
            "line_type": "landline",
            "status": "触达已开客",
        },
        {
            "name": "",
            "email": "",
            "age": 0,
            "gender": "",
            "estimated_value": 0,
            "estimated_equity": 0,
            "last_sale_amount": 0,
            "last_sale_date": "",
            "ownership_type": "",
            "occupancy_type": "",
            "lead_score": 10,
            "score_band": "较弱",
            "line_type": "unknown",
            "status": "未触达",
        },
    ]

    print("Testing compute_tags():")
    for i, tc in enumerate(test_cases):
        tags = compute_tags(**tc)
        print(f"  Test {i+1}: {tags}")