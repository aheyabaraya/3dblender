# sceneloop

**기획 → 3D 제작 → 측정 → 수정을 스스로 반복하는 LangGraph 루프.** 헤드리스 Blender로 공간을 짓고, 결과를 재고,
문제가 생기면 원인이 된 단계로만 되돌아갑니다. 단계가 끝날 때마다 사람이 승인해야 다음으로 넘어갑니다.

*A LangGraph loop that plans, builds, measures and revises a 3D scene in headless Blender. A failure goes back only to
the step that owns it, and a person approves every stage. Code and comments are in English.*

![완성 렌더](docs/final.jpg)

## 한 번의 실행에서 일어난 일

아래는 예제를 실제로 돌린 결과입니다. 답안에 일부러 실수를 넣어, 루프가 찾아내는지 보이게 했습니다.

| 순서 | 무엇을 발견했나 | 어디로 돌아갔나 |
|---|---|---|
| 배치 1차 | 책장과 나무가 서로 겹침 | 배치 |
| 회색 모형 1차 | 카메라에서 가려진 요소가 있음 (Blender에서 광선으로 측정) | 배치 |
| 렌더 1차 | 화면이 너무 어두움 (평균 밝기 측정) | **조명만.** 재질과 배치는 그대로 유지 |

| 조명 수정 전 | 조명 수정 후 |
|---|---|
| ![어두운 렌더](docs/render-r001.jpg) | ![고친 렌더](docs/render-r002.jpg) |

## 구조

```mermaid
flowchart LR
  subgraph concept
    brief --> elements
  end
  subgraph layout_stage[layout]
    layout --> graybox["graybox · Blender"]
  end
  subgraph look
    materials --> render["render · Blender"]
    light --> render
  end
  elements --> P1{{사람 승인}} --> layout
  graybox --> P2{{사람 승인}} --> materials & light
  render --> P3{{사람 승인}} --> done([완료])
  graybox -. 가려짐 .-> layout
  layout -. 요소 문제 .-> elements
  render -. 밝기 .-> light
  render -. "가려짐 (승인된 단계라 사람에게 먼저 물음)" .-> layout
```

- **그래프는 파일입니다.** 순서, 단계, 되돌아갈 곳은 모두 [`graph/graph.yaml`](graph/graph.yaml)에 있습니다. 순서를
  정하고 실행하는 코드에는 노드 이름이 없습니다. 컴파일된 그래프가 이 파일과 같은지는 테스트가 확인합니다.
- **만드는 쪽과 판정하는 쪽이 다릅니다.** 노드마다 그래프 노드가 두 개입니다. 하나는 만들고, 하나는 판정합니다. 판정은
  코드 검사가 먼저 하고, 모델을 연결하면 요소와 배치는 별도의 모델 호출이 한 번 더 봅니다.
- **검사는 원인만 말합니다.** "밝기 문제"라고만 하고, 누가 고칠지는 그래프 파일이 정합니다. 옆에 있는 작업은 다시 하지 않습니다.
- **기준은 저장소입니다.** 실행 상태는 SQLite에 있고, LangGraph 체크포인트는 멈춘 위치만 기억합니다. 중간에 꺼져도 끝난 작업은
  다시 만들지 않습니다.
- **덮어쓰지 않습니다.** 다시 만들 때마다 `r001`, `r002`처럼 새 폴더에 쌓입니다.
- **사람이 끼어드는 곳은 세 곳입니다.** 단계가 끝날 때, 이미 승인한 단계를 다시 열어야 할 때, 같은 문제가 계속 반복될 때입니다.
  뒤의 두 경우 `--approve`는 되돌려 보내기, `--reject`는 문제를 알고도 지금 결과를 받아들이기입니다.

| 파일 | 하는 일 |
|---|---|
| [`seed.py`](src/sceneloop/seed.py) | 그래프 파일을 읽고 잘못된 구조를 거절 |
| [`frontier.py`](src/sceneloop/frontier.py) | 저장된 상태만 보고 다음 할 일 하나를 고름 |
| [`runner.py`](src/sceneloop/runner.py) | LangGraph로 컴파일, 실행, 멈춤, 재개 |
| [`store.py`](src/sceneloop/store.py) | 상태, 되돌림, 승인, 이력 |
| [`gates.py`](src/sceneloop/gates.py) | 겹침, 가려짐, 대비, 밝기 검사 |
| [`executors.py`](src/sceneloop/executors.py) | 노드를 채우는 방법: 파일, 모델 명령, Blender |
| [`scene.py`](src/sceneloop/scene.py) | 치수에서 메시를 만듦 (Blender 없이 테스트 가능) |
| [`build_scene.py`](src/sceneloop/blender_scripts/build_scene.py) | Blender 안에서 짓고, 렌더하고, 측정 |

## 실행

[uv](https://docs.astral.sh/uv/)가 필요합니다. 예제는 준비된 답안을 쓰므로 모델을 부르지 않고 비용도 없습니다.

```bash
uv sync --extra blender
uv run sceneloop start runs/demo --answers examples/reading-pavilion/answers
uv run sceneloop resume runs/demo --approve
```

`resume --approve`는 단계마다 한 번씩, 모두 세 번 입력합니다. 이미지와 `.blend` 파일은 `runs/demo/nodes/`에 생깁니다.

지금 상태와 지나온 과정을 봅니다.

```bash
uv run sceneloop status runs/demo
```

마지막 단계에서 승인 대신 말로 돌려보낼 수도 있습니다. 준비된 답안으로 돌릴 때는 같은 답이 다시 나오고, 모델을 연결하면
이 말이 모델에게 전달됩니다.

```bash
uv run sceneloop resume runs/demo --reject --to light --note "저녁처럼 더 따뜻하게"
```

준비된 답안 대신 모델을 쓰려면, 표준 입력으로 프롬프트를 받는 명령을 넣습니다.

```bash
uv run sceneloop start runs/model --model-command "claude -p" --brief examples/reading-pavilion/brief.md
```

설치된 Blender를 쓰려면 `BLENDER_EXECUTABLE`에 경로를 넣습니다.

## 한계

- 개인 비공개 프로젝트에서 구조만 뽑아 새로 짠 공개판입니다. 레퍼런스 조사, 이미지 생성, 세부 모델링은 들어 있지 않습니다.
- 모델 연결은 가짜 명령으로만 테스트했습니다. 이 공개판을 실제 모델로 끝까지 돌린 기록은 아직 없습니다.
- 한 번에 한 노드씩 실행합니다. 재질과 조명은 서로 독립이지만 동시에 만들지는 않습니다.
- 모양은 여섯 가지뿐이고, 검사는 측정할 수 있는 것만 봅니다. 좋은 공간인지는 사람이 판단합니다.

## 라이선스

All rights reserved. 읽는 것은 자유지만 사용, 복제, 수정, 배포에는 허락이 필요합니다. Blender 안에서 실행되는
`src/sceneloop/blender_scripts/`만 GPL-3.0-or-later입니다. 자세한 내용은 [LICENSE](LICENSE)에 있습니다.
