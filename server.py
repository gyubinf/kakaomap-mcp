"""홍보톡톡용 카카오맵 MCP 서버 (Streamable HTTP, 포트 8000, 경로 /mcp)

환경 변수
- KAKAO_REST_API_KEY (필수): 카카오 디벨로퍼스 앱의 REST API 키
- MCP_API_KEY (선택): 값을 넣으면 요청 헤더 x-api-key 가 같아야만 호출할 수 있음
"""

import os

import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

KAKAO_KEY = os.environ.get("KAKAO_REST_API_KEY", "")
MCP_API_KEY = os.environ.get("MCP_API_KEY", "")
BASE = "https://dapi.kakao.com/v2/local"

mcp = FastMCP("kakaomap", stateless_http=True, json_response=True)


async def _get(path: str, params: dict) -> dict:
    if not KAKAO_KEY:
        raise RuntimeError("KAKAO_REST_API_KEY 환경 변수가 비어 있어요.")
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            f"{BASE}/{path}",
            params=params,
            headers={"Authorization": f"KakaoAK {KAKAO_KEY}"},
        )
        r.raise_for_status()
        return r.json()


async def _locate(address: str) -> dict | None:
    """주소(또는 장소 이름)로 좌표와 행정구역을 찾는다."""
    data = await _get("search/address.json", {"query": address, "size": 1})
    docs = data.get("documents", [])
    if docs:
        d = docs[0]
        region = d.get("address") or d.get("road_address") or {}
        return {
            "x": d["x"],
            "y": d["y"],
            "full_address": d.get("address_name", address),
            "sido": region.get("region_1depth_name", ""),
            "gu": region.get("region_2depth_name", ""),
            "dong": region.get("region_3depth_name", ""),
        }
    data = await _get("search/keyword.json", {"query": address, "size": 1})
    docs = data.get("documents", [])
    if not docs:
        return None
    d = docs[0]
    parts = (d.get("address_name") or "").split()
    return {
        "x": d["x"],
        "y": d["y"],
        "full_address": d.get("address_name", address),
        "sido": parts[0] if len(parts) > 0 else "",
        "gu": parts[1] if len(parts) > 1 else "",
        "dong": parts[2] if len(parts) > 2 else "",
    }


@mcp.tool()
async def get_local_keywords(address: str) -> dict:
    """가게 주소(또는 가게 이름)를 받아 지역 해시태그에 쓸 동네 이름과
    반경 1.5km 안의 가까운 지하철역(최대 3개, 가까운 순)을 돌려준다."""
    loc = await _locate(address)
    if not loc:
        return {"found": False, "message": "주소를 찾지 못했어요. 동 이름까지 넣어 다시 시도해 주세요."}
    st = await _get(
        "search/category.json",
        {"category_group_code": "SW8", "x": loc["x"], "y": loc["y"],
         "radius": 1500, "sort": "distance", "size": 3},
    )
    stations = []
    for s in st.get("documents", []):
        name = s["place_name"].split(" ")[0]  # "성수역 2호선" -> "성수역"
        if name not in [x["name"] for x in stations]:
            stations.append({"name": name, "distance_m": int(s.get("distance") or 0)})
    return {
        "found": True,
        "full_address": loc["full_address"],
        "sido": loc["sido"],
        "gu": loc["gu"],
        "dong": loc["dong"],
        "nearby_stations": stations,
    }


@mcp.tool()
async def search_place(query: str) -> dict:
    """장소 이름이나 키워드로 카카오맵을 검색해 상위 5곳의 이름, 주소, 분류를 돌려준다."""
    data = await _get("search/keyword.json", {"query": query, "size": 5})
    return {
        "places": [
            {
                "name": d["place_name"],
                "address": d.get("road_address_name") or d.get("address_name"),
                "category": d.get("category_name", ""),
                "map_url": d.get("place_url", ""),
            }
            for d in data.get("documents", [])
        ]
    }


async def check_key(request: Request, call_next):
    if request.url.path == "/health":
        return JSONResponse({"ok": True})
    if MCP_API_KEY and request.headers.get("x-api-key") != MCP_API_KEY:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return await call_next(request)


app = mcp.streamable_http_app()
app.add_middleware(BaseHTTPMiddleware, dispatch=check_key)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
