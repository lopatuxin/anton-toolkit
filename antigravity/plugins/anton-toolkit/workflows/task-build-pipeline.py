import json


def bare_agent(name: str) -> str:
    text = str(name or "").strip()
    return text.split(":")[-1] if ":" in text else text


def looks_like_deploy(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(key in lowered for key in ("deploy", "infra", "docker", "compose", "стенд", "инфра"))


def blockers_of(review_result: dict | None) -> list[dict]:
    if not review_result or not review_result.get("findings"):
        return []
    return [f for f in review_result["findings"] if "critical" in str(f.get("severity", "")).lower()]


def non_blockers_of(review_result: dict | None) -> list[dict]:
    if not review_result or not review_result.get("findings"):
        return []
    return [f for f in review_result["findings"] if "critical" not in str(f.get("severity", "")).lower()]


a = args if isinstance(args, dict) else {}
REPO = str(a.get("repo") or "")
TASK = str(a.get("task") or "(задача не передана)")
PLAN_FILE = str(a.get("planFile") or "")
SCOPE_OUT = str(a.get("scopeOut") or "(границы не заданы)")
MODULES = [
    {
        "label": str(m.get("label") or ""),
        "agentType": bare_agent(m.get("agentType")),
        "path": str(m.get("path") or ""),
        "slice": str(m.get("slice") or ""),
    }
    for m in (a.get("modules") or [])
    if isinstance(m, dict) and m.get("agentType")
]
PARALLEL_OK = a.get("parallelOk") is True
REVIEW_TARGET = str(
    a.get("reviewTarget")
    or "текущие изменения рабочего дерева: git status --porcelain, git diff HEAD и все untracked-файлы"
)
WANT_DEPLOY = a.get("deploy") is not False
WANT_QA = a.get("qa") is not False
NEW_SERVICE = a.get("newService") is True

REVIEWER = "code-reviewer"
QA = "qa-engineer"
DEVOPS = "devops"
VERIFY_CAP = 4
FIX_ROUNDS = 2

if not MODULES:
    log("Ни одного модуля не передано — реализовывать нечего.")
    print(json.dumps({"ok": False, "reason": "не передан ни один модуль"}, ensure_ascii=False))
else:
    base = "\n".join([
        f"Репозиторий: {REPO}.",
        f"Задача: {TASK}",
        (
            f"План (прочитать целиком, это спецификация): {PLAN_FILE}"
            if PLAN_FILE
            else "Отдельного файла плана нет — спецификация в тексте задачи выше."
        ),
        f"Вне scope, вперёд не строить: {SCOPE_OUT}",
    ])

    CODER_SCHEMA = {
        "type": "object",
        "additionalProperties": False,
        "required": ["files", "summary", "verification"],
        "properties": {
            "files": {"type": "array", "items": {"type": "string"}, "description": "файл — что сделано, по строке"},
            "summary": {"type": "string"},
            "verification": {"type": "string", "description": "какие команды прогнаны и с каким результатом"},
            "contracts": {"type": "string", "description": "контракты наружу: эндпоинты, форматы запроса и ответа"},
            "openQuestions": {
                "type": "array",
                "items": {"type": "string"},
                "description": "что осталось неоднозначным и решается пользователем",
            },
        },
    }

    REVIEW_SCHEMA = {
        "type": "object",
        "additionalProperties": False,
        "required": ["findings"],
        "properties": {
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["where", "severity", "summary"],
                    "properties": {
                        "where": {"type": "string", "description": "файл:строка"},
                        "severity": {"type": "string", "description": "Critical, Warning или Info"},
                        "confidence": {"type": "string", "description": "high, medium или low"},
                        "area": {
                            "type": "string",
                            "description": "какой модуль или слой: метка модуля, backend, frontend, infra",
                        },
                        "summary": {"type": "string"},
                    },
                },
            },
            "note": {"type": "string"},
        },
    }

    VERDICT_SCHEMA = {
        "type": "object",
        "additionalProperties": False,
        "required": ["real", "why"],
        "properties": {
            "real": {"type": "boolean"},
            "why": {"type": "string"},
        },
    }

    DEVOPS_SCHEMA = {
        "type": "object",
        "additionalProperties": False,
        "required": ["up", "summary"],
        "properties": {
            "up": {"type": "boolean", "description": "отвечает ли приложение после развёртывания"},
            "urls": {"type": "string", "description": "на каких адресах отвечает"},
            "files": {"type": "array", "items": {"type": "string"}},
            "summary": {"type": "string"},
            "blocked": {"type": "string", "description": "что помешало поднять стенд"},
        },
    }

    QA_SCHEMA = {
        "type": "object",
        "additionalProperties": False,
        "required": ["appUp", "bugs", "verdict"],
        "properties": {
            "appUp": {"type": "boolean", "description": "было ли приложение запущено и доступно"},
            "bugs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["area", "summary"],
                    "properties": {
                        "area": {"type": "string", "description": "метка модуля, backend, frontend или deploy"},
                        "where": {"type": "string"},
                        "summary": {"type": "string"},
                        "steps": {"type": "string"},
                    },
                },
            },
            "verdict": {"type": "string", "description": "закрыты ли критерии из плана, одной строкой"},
            "openQuestions": {"type": "array", "items": {"type": "string"}},
        },
    }

    open_questions: list[str] = []

    def collect_questions(result: dict | None) -> None:
        if result and result.get("openQuestions"):
            open_questions.extend(str(q) for q in result["openQuestions"] if q)

    def fixer_for(item: dict) -> str:
        where = str(item.get("where") or "").replace("\\", "/").lower()
        area = str(item.get("area") or "").lower()
        if where:
            for mod in MODULES:
                path_norm = mod["path"].replace("\\", "/").lower()
                if path_norm and path_norm in where:
                    return mod["agentType"]
        if area:
            for mod in MODULES:
                label_norm = mod["label"].lower()
                if label_norm and label_norm in area:
                    return mod["agentType"]
        if looks_like_deploy(area) or looks_like_deploy(where):
            return DEVOPS
        return MODULES[0]["agentType"]

    def label_for(agent_type: str) -> str:
        for mod in MODULES:
            if mod["agentType"] == agent_type:
                return f"правки · {mod['label']}"
        return "правки · стенд" if agent_type == DEVOPS else "правки"

    def fix_prompt(items: list[dict]) -> str:
        lines = [
            base,
            "Почини найденное в уже написанном коде. Ничего сверх списка не строй и соседний код не рефакторь.",
        ]
        for idx, item in enumerate(items, 1):
            where_prefix = f"{item['where']} — " if item.get("where") else ""
            steps_suffix = f" | шаги: {item['steps']}" if item.get("steps") else ""
            lines.append(f"{idx}. {where_prefix}{item.get('summary', '')}{steps_suffix}")
        lines.extend([
            "Тесты, которые ломает правка, чинишь в этой же правке.",
            "Если правка требует решения, которого нет ни в задаче, ни в плане, — не выдумывай: сделай остальное и верни вопрос в openQuestions.",
            "Верни: что исправил и чем проверил.",
        ])
        return "\n".join(lines)

    async def dispatch_fixes(items: list[dict]) -> list[dict]:
        by_fixer: dict[str, list[dict]] = {}
        for item in items:
            target = fixer_for(item)
            by_fixer.setdefault(target, []).append(item)
        targets = list(by_fixer.keys())
        if not targets:
            return []
        results = await parallel(
            targets,
            lambda target: agent(
                prompt=fix_prompt(by_fixer[target]),
                schema=CODER_SCHEMA,
                role=label_for(target),
                type_name=target,
                model="inherit",
            ),
        )
        return [r for r in results if r]

    def coder_prompt(mod: dict, contracts: str) -> str:
        parts = [
            base,
            f"Твой участок: {mod['label']} — {mod['path']}",
            f"Что делаешь именно ты: {mod['slice']}" if mod["slice"] else "",
            (
                "Модуля ещё нет — создаёшь его с нуля по плану: структура, сборочный файл, зависимости, минимальный рабочий каркас. Инфраструктуру (контейнеры, compose) не делаешь, её делает devops."
                if NEW_SERVICE
                else "Код встраивается в существующий: сначала найди аналог того, что собираешься писать, и следуй его паттерну. Соседний код не переписываешь."
            ),
            "Тесты к своей правке пишешь сам, в стиле и на фреймворке, которые уже есть в проекте. Отдельного тест-райтера в этом конвейере нет.",
            "Прогони done-критерии своих соглашений (компиляция, линтер, тесты) и почини всё, что упало.",
            f"Контракты соседнего модуля, которые надо потреблять: {contracts}" if contracts else "",
            "Верни: файлы и что в них сделано, чем проверял, контракты наружу и открытые вопросы.",
        ]
        return "\n".join(p for p in parts if p)

    phase("Реализация")

    built: list[dict] = []
    if len(MODULES) == 1:
        built.append(
            await agent(
                prompt=coder_prompt(MODULES[0], ""),
                schema=CODER_SCHEMA,
                role=MODULES[0]["label"] or MODULES[0]["agentType"],
                type_name=MODULES[0]["agentType"],
                model="inherit",
            )
        )
    elif PARALLEL_OK:
        log(f"Контракты зафиксированы в плане — {len(MODULES)} модуля идут параллельно.")
        built = list(
            await parallel(
                MODULES,
                lambda mod: agent(
                    prompt=coder_prompt(mod, ""),
                    schema=CODER_SCHEMA,
                    role=mod["label"] or mod["agentType"],
                    type_name=mod["agentType"],
                    model="inherit",
                ),
            )
        )
    else:
        log("Контракты в плане не зафиксированы — модули идут по очереди, каждый следующий получает контракты предыдущего.")
        contracts = ""
        for mod in MODULES:
            res = await agent(
                prompt=coder_prompt(mod, contracts),
                schema=CODER_SCHEMA,
                role=mod["label"] or mod["agentType"],
                type_name=mod["agentType"],
                model="inherit",
            )
            built.append(res)
            if res and res.get("contracts"):
                contracts = str(res["contracts"])

    coded = [r for r in built if r]
    for res in coded:
        collect_questions(res)

    if not coded:
        log("Ни один dev-агент не отработал — сборка остановлена.")
        print(json.dumps({"ok": False, "reason": "реализация не выполнена"}, ensure_ascii=False))
    else:
        phase("Ревью")

        module_labels = ", ".join(f"{m['label']} ({m['path']})" for m in MODULES)
        reviewer = agent(
            prompt="\n".join([
                base,
                f"Метки модулей этой задачи: {module_labels}.",
                "Ты ведёшь ревью этой задачи через все круги правок, сохраняя контекст. В конце каждого прохода обновляй отметку ревью (review-mark.ps1 с BypassSandbox: true).",
            ]),
            role="Ревью",
            type_name=REVIEWER,
            model="inherit",
        )

        review = await reviewer(
            "\n".join([
                f"Ревьюишь {REVIEW_TARGET}. Весь код задачи уже написан, включая тесты — смотри его целиком, а не по кускам.",
                "Для каждой находки укажи файл:строку, серьёзность (Critical, Warning, Info), уверенность и область — метку модуля или backend/frontend/infra.",
            ]),
            REVIEW_SCHEMA,
        )

        open_findings = non_blockers_of(review)
        unclosed: list[str] = []
        rejected: list[str] = []
        pending = blockers_of(review)
        round_num = 0

        while round_num < FIX_ROUNDS and pending:
            to_fix = pending
            if round_num == 0:
                to_verify = pending[:VERIFY_CAP]
                if len(pending) > len(to_verify):
                    log(f"Блокеров {len(pending)}, состязательно проверяю первые {len(to_verify)} на flash; остальные идут в правки.")
                verdicts = await parallel(
                    to_verify,
                    lambda finding: agent(
                        prompt="\n".join([
                            f"Репозиторий: {REPO}.",
                            f"План задачи: {PLAN_FILE}" if PLAN_FILE else f"Задача: {TASK}",
                            f"Находка ревью: {finding.get('where', '')} — {finding.get('summary', '')}",
                            "Твоя задача — опровергнуть её. Открой это место в коде и проверь, правда ли там баг: воспроизводится ли описанный сценарий, есть ли выше по стеку проверка, которая его закрывает, не соответствует ли код тому, что просил план.",
                            "Если сомневаешься — считай находку ложной: круг правок стоит дороже пропущенной придирки.",
                            "Верни: real — настоящая ли находка, why — на чём основан вывод.",
                        ]),
                        schema=VERDICT_SCHEMA,
                        role=f"проверка · {finding.get('where') or 'находка'}",
                        type_name="self",
                        model="flash",
                    ),
                )
                checked = []
                for finding, verdict in zip(to_verify, verdicts):
                    if verdict and verdict.get("real"):
                        checked.append(finding)
                    else:
                        why = (verdict.get("why") if verdict else "") or "проверяющий не ответил"
                        rejected.append(f"{finding.get('where', '')} — {finding.get('summary', '')} (проверка сочла ложной: {why})")
                if rejected:
                    log(f"Состязательная проверка отсеяла находок: {len(rejected)}; они уйдут в отчёт как спорные.")
                to_fix = checked + pending[len(to_verify):]
                if not to_fix:
                    pending = []
                    break

            await dispatch_fixes(to_fix)
            round_num += 1
            review = await reviewer(
                f"Повторное ревью (круг {round_num}): проверь только файлы, изменённые после твоего прошлого прохода, подтверди закрытие блокеров и обнови отметку ревью.",
                REVIEW_SCHEMA,
            )
            if not review:
                pending = to_fix
                break
            open_findings = non_blockers_of(review)
            pending = blockers_of(review)

        if pending:
            log(f"Незакрытых блокеров осталось: {len(pending)} — следующий круг не запускаю, отдаю пользователю.")
            unclosed = [f"{f.get('where', '')} — {f.get('summary', '')}" for f in pending]

        phase("Стенд")

        deploy_prompt = "\n".join([
            base,
            "Разверни ЛОКАЛЬНЫЙ стенд на только что написанном коде: пересобери образы и перезапусти, чтобы работала свежая сборка, а не предыдущая.",
            (
                "Сервис новый — контейнерной обвязки может не быть вовсе: создай её по шаблонам своих references."
                if NEW_SERVICE
                else "Существующую обвязку не переписывай — меняй только то, что нужно этой задаче."
            ),
            "Убедись, что приложение действительно отвечает, и верни адреса. Для не-Docker серверов на Windows используй BypassSandbox: true, чтобы qa-engineer мог достучаться до localhost. Удалённые и прод-окружения не трогаешь.",
            "Верни: up — отвечает ли приложение, адреса, что менял и что помешало, если не поднялось.",
        ])

        deploy = None
        code_changed_after_review = False
        if WANT_DEPLOY:
            deploy = await agent(
                prompt=deploy_prompt,
                schema=DEVOPS_SCHEMA,
                role="стенд",
                type_name=DEVOPS,
                model="inherit",
            )
            if deploy and deploy.get("files"):
                code_changed_after_review = True
        else:
            log("Стенд не поднимаю — так решено на шаге планирования.")

        phase("Проверка")

        qa_prompt = "\n".join(
            p
            for p in [
                base,
                "Прогони задачу насквозь против запущенного приложения: API через curl, интерфейс через встроенного субагента browser (invoke_subagent с TypeName='browser', Model='flash'), и стык между ними.",
                (
                    "Критерии — раздел «Тесты» и функциональные требования плана, включая пути отказа, которые он называет."
                    if PLAN_FILE
                    else "Критерии — то, что описано в задаче, включая её пути отказа."
                ),
                f"Стенд подняли здесь: {deploy.get('urls')}" if deploy and deploy.get("urls") else "",
                f"Каждый баг маршрутизируй областью — метка модуля ({', '.join(m['label'] for m in MODULES)}) или deploy, если сломана инфраструктура.",
                "Если приложение недоступно — верни appUp=false и не тестируй.",
            ]
            if p
        )

        qa = None
        qa_skipped = ""
        if not WANT_QA:
            qa_skipped = "QA отключён на шаге планирования"
            log("QA пропускаю — так решено на шаге планирования.")
        elif WANT_DEPLOY and (not deploy or deploy.get("up") is not True):
            reason = (deploy.get("blocked") or deploy.get("summary")) if deploy else "devops не отчитался"
            qa_skipped = f"стенд не поднялся: {reason}"
            log("Стенд не поднялся — QA не запускаю, отдаю причину пользователю.")
        else:
            qa = await agent(prompt=qa_prompt, schema=QA_SCHEMA, role="QA", type_name=QA, model="inherit")
            collect_questions(qa)

            if qa and qa.get("appUp") is False and WANT_DEPLOY:
                log("QA не достучался до приложения — пересобираю стенд и пробую ещё раз.")
                deploy = await agent(
                    prompt=deploy_prompt + "\nQA не достучался до приложения: разберись, почему, пересобери и перезапусти.",
                    schema=DEVOPS_SCHEMA,
                    role="пересборка стенда",
                    type_name=DEVOPS,
                    model="inherit",
                )
                if deploy and deploy.get("files"):
                    code_changed_after_review = True
                if deploy and deploy.get("up") is True:
                    qa = await agent(prompt=qa_prompt, schema=QA_SCHEMA, role="QA (повтор)", type_name=QA, model="inherit")
                    collect_questions(qa)
                else:
                    reason = (deploy.get("blocked") or deploy.get("summary")) if deploy else "devops не отчитался"
                    qa_skipped = f"приложение не поднялось со второй попытки: {reason}"

            if qa and qa.get("appUp") is False and not WANT_DEPLOY:
                qa_skipped = "приложение не запущено, а разворачивать стенд не просили"

            if qa and qa.get("appUp") is not False and qa.get("bugs"):
                log(f"QA нашёл багов: {len(qa['bugs'])} — отправляю на правку.")
                await dispatch_fixes(qa["bugs"])
                code_changed_after_review = True
                if WANT_DEPLOY:
                    deploy = await agent(
                        prompt=deploy_prompt + "\nПравки после QA уже в репозитории — пересобери стенд под них.",
                        schema=DEVOPS_SCHEMA,
                        role="стенд после правок",
                        type_name=DEVOPS,
                        model="inherit",
                    )
                qa = await agent(
                    prompt=qa_prompt + "\nЭто повторный прогон после правок: проверь исправленное и то, чего оно касается.",
                    schema=QA_SCHEMA,
                    role="QA после правок",
                    type_name=QA,
                    model="inherit",
                )
                collect_questions(qa)

        if code_changed_after_review:
            phase("Финальное ревью")
            delta = await reviewer(
                "Финальный лёгкий проход по файлам, изменённым после твоего прошлого ревью (правки после QA или инфраструктуры). Обнови отметку ревью.",
                REVIEW_SCHEMA,
            )
            if delta:
                for finding in blockers_of(delta):
                    unclosed.append(f"{finding.get('where', '')} — {finding.get('summary', '')}")
                open_findings.extend(non_blockers_of(delta))
        else:
            log("После ревью код и инфраструктура не менялись — лишний финальный проход ревью пропущен.")

        del reviewer

        result = {
            "ok": True,
            "modules": [
                {
                    "label": MODULES[i]["label"] if i < len(MODULES) else "",
                    "files": r.get("files") or [],
                    "summary": r.get("summary") or "",
                    "verification": r.get("verification") or "",
                }
                for i, r in enumerate(built)
                if r
            ],
            "deploy": (
                {
                    "up": deploy.get("up") is True,
                    "urls": deploy.get("urls") or "",
                    "summary": deploy.get("summary") or "",
                    "blocked": deploy.get("blocked") or "",
                }
                if deploy
                else None
            ),
            "qa": (
                {
                    "verdict": qa.get("verdict") or "",
                    "appUp": qa.get("appUp") is not False,
                    "bugsLeft": len(qa.get("bugs") or []),
                }
                if qa
                else None
            ),
            "qaSkipped": qa_skipped,
            "blockersLeft": unclosed,
            "blockersRejected": rejected,
            "findings": [
                f"{f.get('where', '')} [{f.get('severity', '')}{', ' + f['confidence'] if f.get('confidence') else ''}] — {f.get('summary', '')}"
                for f in open_findings
            ],
            "openQuestions": open_questions,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
