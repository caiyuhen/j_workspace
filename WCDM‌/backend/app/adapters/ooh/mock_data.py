"""Mock 患者数据源：与模板患者（2 型糖尿病 + 原发性高血压）一致的确定性数据，供离线跑通。"""
from __future__ import annotations


def device_data(patient_id: int) -> list[dict]:
    return [
        {
            "id": 1001,
            "userId": patient_id,
            "studioId": 5,
            "intervalTime": "2026-10-25 22:30:00",
            "dataType": 1,
            "dataValue": "3",
            "timeType": None,
            "dataUnit": None,
            "source": "ring",
            "val": 3.0,
            "alert": False,
        },
        {
            "id": 1002,
            "userId": patient_id,
            "studioId": 5,
            "intervalTime": "2026-10-26 07:10:00",
            "dataType": 2,
            "dataValue": "78",
            "timeType": None,
            "dataUnit": "bpm",
            "source": "band",
            "val": 78.0,
            "alert": False,
        },
    ]


def survey_results(patient_id: int, studio_id: int | None = None) -> dict:
    return {
        "1": [
            {
                "questionnaireId": 10,
                "questionnaireName": "匹兹堡睡眠质量指数",
                "classCode": "PSQI",
                "className": "睡眠质量",
                "classScore": "8",
                "createTime": "2026-10-20 10:00:00",
            }
        ],
        "2": [
            {
                "questionnaireId": 11,
                "questionnaireName": "广泛性焦虑量表",
                "classCode": "GAD-7",
                "className": "心理状态",
                "classScore": "6",
                "createTime": "2026-10-21 09:00:00",
            }
        ],
    }


def task_completion(patient_id: int) -> list[dict]:
    return [
        {
            "schemeName": "高血压管理方案",
            "tasks": [
                {
                    "itemTypeName": "提醒",
                    "itemContent": "每日记录血压",
                    "status": 0,
                    "feedbackStatus": 2,
                    "jobType": 18,
                    "isMust": True,
                    "needData": 7.0,
                    "feedbackData": 5.0,
                }
            ],
        }
    ]


def diagnosis_data(patient_id: int) -> list[dict]:
    return [
        {
            "diagnosisIndex": 1,
            "batchNo": "B20261001",
            "createDate": "2026-10-01",
            "menuList": [],
        }
    ]


def latest_plan(patient_id: int) -> dict | None:
    """Mock 患者暂无人计划，返回 None 以触发自动生成。"""
    return None
