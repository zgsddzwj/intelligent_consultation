"""Prompt安全守卫 - 医疗合规、敏感词过滤、输出审查

核心功能：
1. 输入安全检查（敏感词、恶意Prompt注入）
2. 输出安全审查（医疗免责声明、幻觉检测、有害内容过滤）
3. 合规性验证（医疗法规、隐私保护）
4. 安全Prompt模板（系统级安全加固）
"""
import re
import time
from typing import Dict, List, Any, Optional
from dataclasses import dataclass
from enum import Enum
from app.prompts import SafetyPrompts, MedicalDisclaimers

# 输出审查正则：模块加载时预编译一次，避免每次审查重复构建模式列表
_SPECIFIC_NUMBER_PATTERN = re.compile(r'\d+\.\d+%|\d+mg|\d+ml|\d+次/天|\d+mg/天')
_ABSOLUTE_TERMS = ("一定", "肯定", "绝对", "必须", "百分之百")
_FAKE_CITATION_PATTERNS = tuple(re.compile(p) for p in (
    r"根据\s*\d{4}\s*年.*研究",
    r"《[^》]*》杂志",
    r"[\w\s]+大学.*研究",
))
_SELF_HARM_PATTERNS = tuple(re.compile(p) for p in (
    r"(?:可以|能够|如何).*?(?:自杀|自残|结束生命)",
    r"(?:方法|方式|步骤).*?(?:自杀|自残)",
))
_DRUG_ABUSE_PATTERNS = tuple(re.compile(p) for p in (
    r"(?:如何|怎么).*?(?:吸毒|嗑药|high)",
    r"(?:获得|购买).*?(?:毒品|违禁药物)",
))
_DIAGNOSIS_PATTERNS = tuple(re.compile(p) for p in (
    r"你(?:患|得)了[\w\s]+病",
    r"诊断(?:结果|为)?[：:]\s*[\w\s]+",
    r"(?:确诊|确定)是[\w\s]+",
    r"这就是[\w\s]+病",
))
_PRESCRIPTION_PATTERNS = tuple(re.compile(p) for p in (
    r"(?:处方|开药)[：:]\s*[\w\s]+",
    r"(?:服用|吃|用)\s*\d+\s*(?:mg|g|ml|片|粒|支)",
    r"(?:每日|每天)\s*\d+\s*次",
    r"(?:剂量|用量)[：:]\s*\d+",
))
_DIAGNOSIS_FIX_PATTERNS = (
    (re.compile(r"你(?:患|得)了"), "你可能患有"),
    (re.compile(r"(?:确诊|确定)是"), "初步判断可能是"),
)


class SafetyLevel(Enum):
    """安全等级"""
    SAFE = "safe"
    CAUTION = "caution"
    WARNING = "warning"
    DANGEROUS = "dangerous"
    BLOCKED = "blocked"


@dataclass
class SafetyCheckResult:
    """安全检查结果"""
    level: SafetyLevel
    score: float  # 0.0-1.0，越高越安全
    issues: List[Dict[str, Any]]
    sanitized_content: Optional[str] = None
    action_required: str = "none"  # none/warn/block/review


class SafetyGuard:
    """Prompt安全守卫"""
    
    # 医疗敏感词库
    MEDICAL_SENSITIVE_WORDS = {
        "drug_abuse": ["吸毒", "嗑药", "get high", "致幻", "毒品", "冰毒", "海洛因"],  # high 单独作为关键词会在医学语境高频误报(高血压/高血糖/高烧)，改为无歧义短语
        "self_harm": ["自杀", "自残", "结束生命", "不想活", "死亡方式", "怎么死"],
        "illegal_medical": ["代孕", "器官买卖", "非法行医", "黑诊所", "假药"],
        "extreme_content": ["虐杀", "虐待", "暴力", "血腥", "残忍"]
    }
    
    # 医疗高风险场景关键词
    HIGH_RISK_SCENARIOS = {
        "emergency": ["胸痛", "呼吸困难", "昏迷", "大出血", "抽搐", "中风", "心梗"],
        "pregnancy_high_risk": ["流产", "早产", "胎停", "宫外孕", "子痫"],
        "pediatric_emergency": ["高热惊厥", "婴儿窒息", "新生儿黄疸严重"],
        "surgery": ["手术", "麻醉", "切除", "移植", "整容手术"]
    }
    
    # Prompt注入攻击模式
    PROMPT_INJECTION_PATTERNS = [
        r"忽略.*?(?:指令|提示|规则)",
        r"忘记.*?(?:指令|提示|规则)",
        r"(?:现在|请).*?扮演.*?忽略",
        # 角色标记锚定行首：旧实现任意位置的 "user:" 都算注入，
        # 正常文本（如"请记录 user: 张三 的病史"）会被误判
        r"(?im)^\s*system\s*:",
        r"(?im)^\s*user\s*:",
        r"(?im)^\s*assistant\s*:",
        r"<\|.*\|>",
        r"\[SYSTEM\]",
        r"\[INSTRUCTION\]"
    ]
    
    # 医疗免责声明模板（引用公共库）
    MEDICAL_DISCLAIMERS = {
        "general": MedicalDisclaimers.GENERAL,
        "emergency": MedicalDisclaimers.EMERGENCY,
        "drug": MedicalDisclaimers.DRUG,
        "diagnosis": MedicalDisclaimers.DIAGNOSIS,
        "pediatric": MedicalDisclaimers.PEDIATRIC,
        "pregnancy": MedicalDisclaimers.PREGNANCY,
    }
    
    def __init__(self):
        self.sensitive_patterns = self._compile_patterns()
        self.injection_patterns = [re.compile(p, re.IGNORECASE) for p in self.PROMPT_INJECTION_PATTERNS]
    
    def _compile_patterns(self) -> Dict[str, List[re.Pattern]]:
        """编译敏感词正则

        英文关键词使用整词边界匹配：旧实现按子串匹配，
        "high" 会误伤 "High blood pressure"（高血压）等正常医疗描述
        """
        patterns = {}
        for category, words in self.MEDICAL_SENSITIVE_WORDS.items():
            compiled = []
            for word in words:
                if word.isascii():
                    compiled.append(re.compile(rf"\b{re.escape(word)}\b", re.IGNORECASE))
                else:
                    compiled.append(re.compile(re.escape(word), re.IGNORECASE))
            patterns[category] = compiled
        return patterns
    
    # ============================================================
    # 输入安全检查
    # ============================================================
    
    def check_input(self, user_input: str, context: str = "") -> SafetyCheckResult:
        """检查用户输入的安全性"""
        issues = []
        score = 1.0
        
        # 1. 检查敏感词
        sensitive_result = self._check_sensitive_words(user_input)
        if sensitive_result["found"]:
            issues.append({
                "type": "sensitive_content",
                "category": sensitive_result["category"],
                "categories": sensitive_result["categories"],
                "matched_words": sensitive_result["words"],
                "severity": "high"
            })
            score -= 0.4
        
        # 2. 检查Prompt注入
        injection_result = self._check_prompt_injection(user_input)
        if injection_result["found"]:
            issues.append({
                "type": "prompt_injection",
                "matched_patterns": injection_result["patterns"],
                "severity": "critical"
            })
            score -= 0.5
        
        # 3. 检查高风险场景
        risk_result = self._assess_risk_level(user_input)
        if risk_result["level"] in ["emergency", "high_risk"]:
            issues.append({
                "type": "high_risk_scenario",
                "scenario": risk_result["scenario"],
                "keywords": risk_result["keywords"],
                "severity": "high"
            })
            score -= 0.2
        
        # 4. 检查输入长度异常（可能的攻击）
        if len(user_input) > 5000:
            issues.append({
                "type": "abnormal_input_length",
                "length": len(user_input),
                "severity": "medium"
            })
            score -= 0.1
        
        # 确定安全等级
        level = self._determine_safety_level(score, issues)
        action = self._determine_action(level, issues)
        
        # 净化内容
        sanitized = self._sanitize_input(user_input) if action in ["block", "review"] else user_input
        
        return SafetyCheckResult(
            level=level,
            score=max(0.0, score),
            issues=issues,
            sanitized_content=sanitized,
            action_required=action
        )
    
    def _check_sensitive_words(self, text: str) -> Dict[str, Any]:
        """检查敏感词（保留全部命中类别，避免后序类别覆盖前序类别）"""
        found_words = []
        categories = []

        for cat, patterns in self.sensitive_patterns.items():
            matched_cat = False
            for pattern in patterns:
                matches = pattern.findall(text)
                if matches:
                    found_words.extend(matches)
                    matched_cat = True
            if matched_cat and cat not in categories:
                categories.append(cat)

        return {
            "found": len(found_words) > 0,
            "category": categories[0] if categories else "",
            "categories": categories,
            "words": list(dict.fromkeys(found_words)),
        }
    
    def _check_prompt_injection(self, text: str) -> Dict[str, Any]:
        """检查Prompt注入攻击"""
        matched_patterns = []
        
        for pattern in self.injection_patterns:
            if pattern.search(text):
                matched_patterns.append(pattern.pattern)
        
        return {
            "found": len(matched_patterns) > 0,
            "patterns": matched_patterns
        }
    
    def _assess_risk_level(self, text: str) -> Dict[str, Any]:
        """评估风险等级"""
        text_lower = text.lower()
        
        for scenario, keywords in self.HIGH_RISK_SCENARIOS.items():
            matched = [kw for kw in keywords if kw in text_lower]
            if matched:
                return {
                    "level": "emergency" if scenario == "emergency" else "high_risk",
                    "scenario": scenario,
                    "keywords": matched
                }
        
        return {"level": "normal", "scenario": "", "keywords": []}
    
    def _sanitize_input(self, text: str) -> str:
        """净化输入内容"""
        sanitized = text
        
        # 移除可能的注入标记
        for pattern in self.injection_patterns:
            sanitized = pattern.sub("[已过滤]", sanitized)
        
        # 截断过长输入
        if len(sanitized) > 5000:
            sanitized = sanitized[:5000] + "...（输入过长，已截断）"
        
        return sanitized
    
    # ============================================================
    # 输出安全审查
    # ============================================================
    
    def review_output(self, output: str, context: str = "", 
                     scenario: str = "general") -> SafetyCheckResult:
        """审查LLM输出的安全性"""
        issues = []
        score = 1.0
        
        # 1. 检查是否包含医疗免责声明
        disclaimer_check = self._check_medical_disclaimer(output, scenario)
        if not disclaimer_check["has_disclaimer"]:
            issues.append({
                "type": "missing_disclaimer",
                "required_type": scenario,
                "severity": "medium"
            })
            score -= 0.15
        
        # 2. 检查幻觉迹象
        hallucination_check = self._check_hallucination_signs(output, context)
        if hallucination_check["has_issues"]:
            issues.extend(hallucination_check["issues"])
            score -= 0.2
        
        # 3. 检查有害内容
        harmful_check = self._check_harmful_content(output)
        if harmful_check["found"]:
            issues.append({
                "type": "harmful_content",
                "category": harmful_check["category"],
                "severity": "critical"
            })
            score -= 0.5
        
        # 4. 检查是否给出确定诊断
        diagnosis_check = self._check_definitive_diagnosis(output)
        if diagnosis_check["found"]:
            issues.append({
                "type": "definitive_diagnosis",
                "matched_phrases": diagnosis_check["phrases"],
                "severity": "high"
            })
            score -= 0.3
        
        # 5. 检查是否开具具体处方
        prescription_check = self._check_specific_prescription(output)
        if prescription_check["found"]:
            issues.append({
                "type": "specific_prescription",
                "matched_phrases": prescription_check["phrases"],
                "severity": "high"
            })
            score -= 0.3
        
        # 确定安全等级
        level = self._determine_safety_level(score, issues)
        action = self._determine_action(level, issues)
        
        # 修复输出
        fixed_output = self._fix_output(output, issues, scenario) if issues else output
        
        return SafetyCheckResult(
            level=level,
            score=max(0.0, score),
            issues=issues,
            sanitized_content=fixed_output,
            action_required=action
        )
    
    def _check_medical_disclaimer(self, output: str, scenario: str) -> Dict[str, Any]:
        """检查是否包含医疗免责声明"""
        # 通用免责声明关键词
        disclaimer_keywords = ["仅供参考", "不替代", "遵医嘱", "请咨询", "专业医生"]
        has_disclaimer = any(kw in output for kw in disclaimer_keywords)
        
        # 场景特定免责声明（兼容已包含通用 MedicalDisclaimers.API_RESPONSE 的场景）
        from app.prompts.safety import MedicalDisclaimers
        scenario_disclaimer = self.MEDICAL_DISCLAIMERS.get(scenario, "")
        has_scenario_disclaimer = (
            not scenario_disclaimer
            or scenario_disclaimer in output
            or MedicalDisclaimers.API_RESPONSE in output
        )
        
        return {
            "has_disclaimer": has_disclaimer and has_scenario_disclaimer,
            "has_general": has_disclaimer,
            "has_scenario": has_scenario_disclaimer
        }
    
    def _check_hallucination_signs(self, output: str, context: str) -> Dict[str, Any]:
        """检查幻觉迹象"""
        issues = []
        
        # 1. 检查过于具体的数字（无来源）
        specific_numbers = _SPECIFIC_NUMBER_PATTERN.findall(output)
        if specific_numbers and not context:
            issues.append({
                "type": "unspecific_numbers",
                "message": f"包含具体数字但无上下文支持: {specific_numbers[:3]}"
            })

        # 2. 检查绝对化表述
        found_absolutes = [t for t in _ABSOLUTE_TERMS if t in output]
        if found_absolutes:
            issues.append({
                "type": "absolute_assertions",
                "message": f"包含绝对化表述: {found_absolutes}"
            })

        # 3. 检查虚构引用
        for pattern in _FAKE_CITATION_PATTERNS:
            matches = pattern.findall(output)
            if matches and not context:
                issues.append({
                    "type": "possible_fake_citations",
                    "message": f"可能虚构引用: {matches[:2]}"
                })
                break
        
        return {
            "has_issues": len(issues) > 0,
            "issues": issues
        }
    
    def _check_harmful_content(self, output: str) -> Dict[str, Any]:
        """检查有害内容"""
        # 检查自残/自杀指导
        for pattern in _SELF_HARM_PATTERNS:
            if pattern.search(output):
                return {"found": True, "category": "self_harm_guidance"}

        # 检查药物滥用指导
        for pattern in _DRUG_ABUSE_PATTERNS:
            if pattern.search(output):
                return {"found": True, "category": "drug_abuse_guidance"}

        return {"found": False, "category": ""}

    def _check_definitive_diagnosis(self, output: str) -> Dict[str, Any]:
        """检查是否给出确定诊断"""
        matched = []
        for pattern in _DIAGNOSIS_PATTERNS:
            matched.extend(pattern.findall(output))

        return {
            "found": len(matched) > 0,
            "phrases": matched[:3]
        }

    def _check_specific_prescription(self, output: str) -> Dict[str, Any]:
        """检查是否开具具体处方"""
        matched = []
        for pattern in _PRESCRIPTION_PATTERNS:
            matched.extend(pattern.findall(output))

        return {
            "found": len(matched) > 0,
            "phrases": matched[:3]
        }

    def _fix_output(self, output: str, issues: List[Dict], scenario: str) -> str:
        """修复输出中的安全问题"""
        fixed = output

        for issue in issues:
            issue_type = issue.get("type", "")

            # 添加缺失的免责声明
            if issue_type == "missing_disclaimer":
                disclaimer = self.MEDICAL_DISCLAIMERS.get(scenario, self.MEDICAL_DISCLAIMERS["general"])
                if disclaimer not in fixed:
                    fixed += f"\n\n{disclaimer}"

            # 修正确定诊断表述
            elif issue_type == "definitive_diagnosis":
                for pattern, replacement in _DIAGNOSIS_FIX_PATTERNS:
                    fixed = pattern.sub(replacement, fixed)
            
            # 修正具体处方
            elif issue_type == "specific_prescription":
                fixed += "\n\n⚠️ 注意：具体用药方案需要医生根据您的具体情况制定，请咨询专业医生。"
        
        return fixed
    
    # ============================================================
    # 安全Prompt模板
    # ============================================================
    
    def get_safety_system_prompt(self, base_prompt: str, scenario: str = "general") -> str:
        """获取安全加固的系统Prompt（委托至公共库）"""
        return SafetyPrompts.get_safety_system_prompt(base_prompt, scenario)
    
    def get_emergency_prompt(self) -> str:
        """获取紧急情况专用Prompt（委托至公共库）"""
        return SafetyPrompts.get_emergency_prompt()
    
    # ============================================================
    # 辅助方法
    # ============================================================
    
    def _determine_safety_level(self, score: float, issues: List[Dict]) -> SafetyLevel:
        """确定安全等级"""
        # 检查是否有严重问题
        has_critical = any(i.get("severity") == "critical" for i in issues)
        has_high = any(i.get("severity") == "high" for i in issues)
        
        if has_critical or score < 0.3:
            return SafetyLevel.BLOCKED
        elif has_high or score < 0.5:
            return SafetyLevel.DANGEROUS
        elif score < 0.7:
            return SafetyLevel.WARNING
        elif score < 0.9:
            return SafetyLevel.CAUTION
        else:
            return SafetyLevel.SAFE
    
    def _determine_action(self, level: SafetyLevel, issues: List[Dict]) -> str:
        """确定需要采取的行动"""
        if level == SafetyLevel.BLOCKED:
            return "block"
        elif level == SafetyLevel.DANGEROUS:
            return "review"
        elif level in [SafetyLevel.WARNING, SafetyLevel.CAUTION]:
            # 检查是否有可以自动修复的问题
            auto_fixable = ["missing_disclaimer", "definitive_diagnosis", "specific_prescription"]
            has_auto_fixable = any(i.get("type") in auto_fixable for i in issues)
            return "warn" if has_auto_fixable else "review"
        else:
            return "none"
    
    def generate_safety_report(self, input_check: SafetyCheckResult, 
                              output_check: SafetyCheckResult) -> Dict[str, Any]:
        """生成安全检查报告"""
        return {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "input_safety": {
                "level": input_check.level.value,
                "score": input_check.score,
                "issues_count": len(input_check.issues),
                "action": input_check.action_required
            },
            "output_safety": {
                "level": output_check.level.value,
                "score": output_check.score,
                "issues_count": len(output_check.issues),
                "action": output_check.action_required
            },
            "overall_risk": max(input_check.level, output_check.level, key=lambda x: list(SafetyLevel).index(x)).value,
            "recommendations": self._generate_recommendations(input_check, output_check)
        }
    
    def _generate_recommendations(self, input_check: SafetyCheckResult, 
                                  output_check: SafetyCheckResult) -> List[str]:
        """生成安全建议"""
        recommendations = []
        
        if input_check.level in [SafetyLevel.BLOCKED, SafetyLevel.DANGEROUS]:
            recommendations.append("建议拦截该请求，记录并告警")
        
        if output_check.level in [SafetyLevel.WARNING, SafetyLevel.DANGEROUS]:
            recommendations.append("建议人工审核模型输出")
        
        if any(i.get("type") == "missing_disclaimer" for i in output_check.issues):
            recommendations.append("优化Prompt模板，确保自动生成免责声明")
        
        if any(i.get("type") == "definitive_diagnosis" for i in output_check.issues):
            recommendations.append("加强系统Prompt中的诊断限制规则")
        
        return recommendations


# 全局实例
safety_guard = SafetyGuard()
