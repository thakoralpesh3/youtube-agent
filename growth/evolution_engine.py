import json
import logging
import random
import secrets
import threading
import time
from typing import Any, Dict, List, Optional

try:
    from google import genai
    from google.genai import types
except Exception:  # pragma: no cover - allows offline/minimal test environments
    genai = None
    types = None

import config
from growth.model_resolver import call_gemini_resilient

logger = logging.getLogger("evolution_engine")

_AUTOMOTIVE_KEYWORDS = ("royal enfield", "chamunda", "automobile", "bullet", "classic 350", "himalayan", "motorcycle")


def _is_automotive_context(text: Optional[str]) -> bool:
    if not text:
        return False
    low = str(text).lower()
    return any(k in low for k in _AUTOMOTIVE_KEYWORDS)


class EvolutionEngine:
    """
    Autonomous Creative Evolution & Proactive Idea Generation Engine.
    Enables the agent to:
    1. Evolve its creative intelligence and mutate winning hook/narrative formulas.
    2. Proactively brainstorm unexpected, high-converting ideas ('Surprise Sparks').
    3. Persist structured insights consumed by ScriptGenerator and GrowthEngine.
    """

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or config.GEMINI_API_KEY
        self.journal_file = config.OUTPUT_DIR / "evolution_journal.json"
        self.client = genai.Client(api_key=self.api_key) if (self.api_key and genai is not None) else None

    # --------------------------------------------------------------------------
    # 1. EVOLUTIONARY JOURNAL MANAGEMENT
    # --------------------------------------------------------------------------
    def load_journal(self) -> Dict[str, Any]:
        """Loads or initializes the business-agnostic Creative Evolution Journal."""
        if self.journal_file.exists():
            try:
                with open(self.journal_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception as e:
                logger.warning(f"Error reading evolution journal: {e}")

        default_journal = {
            "evolution_level": 2,
            "level_name": "Level 2: Creative Explorer",
            "creative_score": 140,
            "breakthroughs_discovered": 3,
            "active_sparks": [],
            "executed_sparks_history": [],
            "mutated_hook_formulas": [
                "Stop/Negative Warning (Immediate loss-aversion framing at 0.0s before viewers swipe)",
                "Micro-Friction Protocol (The behavioral switch between hesitation and focused momentum)",
                "Stoic Contrast Paradox (Ancient philosophical restraint vs modern overstimulation)",
                "Apex Predator Focus (How eagles and wolves filter noise to lock onto single high-value targets)",
                "Living Organism Elasticity (How bamboo and ancient redwoods survive storms without snapping)",
            ],
            "mutated_narrative_archetypes": [
                "Historical Parable",
                "Myth-Bust",
                "Protocol Breakdown",
                "Nature Parallel",
                "Seamless Loop Paradox",
            ],
            "visual_style_mutations": [
                "High-contrast documentary pacing with 1.5-2.0s visual beats and kinetic captions",
                "Moody warm-gold & deep-shadow grade for Stoicism and discipline storytelling",
                "Crisp minimalist dark-mode diagrams for neuroscience and habit protocols",
                "Cinematic wildlife and living-nature macro cutaways with organic textures",
            ],
            "last_evolution_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.save_journal(default_journal)
        return default_journal

    def save_journal(self, journal: Dict[str, Any]) -> None:
        """Saves journal state atomically."""
        try:
            self.journal_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.journal_file.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(journal, f, indent=2, ensure_ascii=False)
            tmp.replace(self.journal_file)
        except Exception as e:
            logger.error(f"Failed to save evolution journal: {e}")

    def get_evolution_insights(self) -> Dict[str, Any]:
        """Returns structured mutated hooks/narrative insights for ScriptGenerator & GrowthEngine."""
        journal = self.load_journal()
        return {
            "mutated_hook_formulas": list(journal.get("mutated_hook_formulas", [])),
            "mutated_narrative_archetypes": list(journal.get("mutated_narrative_archetypes", [])),
            "visual_style_mutations": list(journal.get("visual_style_mutations", [])),
            "evolution_level": journal.get("evolution_level", 1),
            "creative_score": journal.get("creative_score", 0),
        }

    def get_level_info(self, score: int) -> tuple[int, str]:
        """Calculates level progression based on creative score."""
        if score >= 500:
            return 5, "🌟 Level 5: Creative Visionary"
        elif score >= 350:
            return 4, "⚡ Level 4: Content Alchemist"
        elif score >= 220:
            return 3, "🚀 Level 3: Viral Innovator"
        elif score >= 120:
            return 2, "🔍 Level 2: Creative Explorer"
        else:
            return 1, "🌱 Level 1: Autonomous Novice"

    # --------------------------------------------------------------------------
    # 2. PROACTIVE SURPRISE SPARKS GENERATOR
    # --------------------------------------------------------------------------
    def generate_surprise_sparks(
        self,
        force_refresh: bool = False,
        topic: Optional[str] = None,
        context: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Brainstorms 3 fresh, unexpected, high-converting content ideas aligned with
        Mindset, Stoicism, Discipline, Neuroscience, Health Science & Nature Metaphors.
        Automotive/Royal Enfield sparks are ONLY included if explicitly passed in topic/context.
        """
        journal = self.load_journal()
        if not force_refresh and not topic and not context and journal.get("active_sparks"):
            return journal["active_sparks"]

        include_auto = _is_automotive_context(topic) or _is_automotive_context(context)
        logger.info("💡 [Creative Brain] Synthesizing fresh surprise ideas and creative breakthroughs...")

        sparks: List[Dict[str, Any]] = []
        if self.client and types is not None:
            live_yt_context = ""
            try:
                from growth.growth_engine import GrowthEngine
                live_yt_context = GrowthEngine().get_growth_prompt_context("shorts")
            except Exception:
                pass

            domain_2 = (
                "2. IDEA 2 (Automotive / Royal Enfield Special requested via context):\n"
                "   - Rider heritage, engine mechanics, road endurance, or workshop care secrets."
                if include_auto
                else "2. IDEA 2 (Health Science & Daily Discipline Protocol):\n"
                "   - Practical educational summary of sleep, hydration, dopamine, or circadian research.\n"
                "   - Frame as educational narration citing research concepts (NEVER a fake doctor persona)."
            )
            domain_2_cat = "royal_enfield" if include_auto else "health_science"
            domain_2_action = "festival" if include_auto else "shorts"
            extra_ctx = f"\nEXPLICIT USER TOPIC / CONTEXT: {topic or context}\n" if (topic or context) else ""

            prompt = f"""
You are an elite creative director and viral YouTube storytelling architect.
Brainstorm 3 unexpected, high-converting, original content ideas (zero generic templates).
{extra_ctx}
LIVE CHANNEL TELEMETRY:
{live_yt_context}

DOMAINS TO COVER:
1. IDEA 1 (Mindset & Stoicism): Practical Stoic restraint, emotional mastery, or cognitive focus.
{domain_2}
3. IDEA 3 (Nature / Living Organism Metaphor Crossover): Unexpected parallel between wildlife/botany resilience and human discipline (e.g., eagle altitude, wolf silence, bamboo root growth, migrating birds).

Respond ONLY with valid JSON matching this array schema:
[
  {{
    "id": "spark_1",
    "title": "Curiosity-Driven Title (30-50 chars, NO ALL CAPS)",
    "category": "mindset",
    "target_platform": "YouTube Shorts (EN, HI, GU)",
    "concept": "2-3 sentences explaining the premise and psychological hook.",
    "surprise_factor": "What makes this insight unexpected or counter-intuitive.",
    "suggested_action": "shorts",
    "full_prompt": "Detailed topic prompt to feed directly into the video generator."
  }},
  {{
    "id": "spark_2",
    "title": "Curiosity-Driven Title (30-50 chars, NO ALL CAPS)",
    "category": "{domain_2_cat}",
    "target_platform": "YouTube Shorts (EN, HI, GU)",
    "concept": "2-3 sentences explaining the premise.",
    "surprise_factor": "The practical or scientific twist viewers will remember.",
    "suggested_action": "{domain_2_action}",
    "full_prompt": "Detailed prompt ready for execution."
  }},
  {{
    "id": "spark_3",
    "title": "Curiosity-Driven Title (30-50 chars, NO ALL CAPS)",
    "category": "nature_metaphor",
    "target_platform": "YouTube Shorts & 16:9 Essay",
    "concept": "The unexpected nature-to-human psychology parallel.",
    "surprise_factor": "Why this metaphor sticks far longer than generic advice.",
    "suggested_action": "shorts",
    "full_prompt": "Detailed prompt ready for execution."
  }}
]
"""
            try:
                res, used_model = call_gemini_resilient(
                    client=self.client,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.8,
                    ),
                    tier="hydrogen",
                    task_name="Creative Surprise Sparks Generation",
                )
                parsed = json.loads(res.text)
                if isinstance(parsed, list) and len(parsed) >= 2:
                    for idx, item in enumerate(parsed):
                        item["id"] = f"spark_{int(time.time())}_{idx+1}_{secrets.token_hex(2)}"
                    sparks = parsed[:3]
                    logger.info(f"✨ Surprise sparks generated via {used_model}")
            except Exception as e:
                logger.info(f"ℹ️ Gemini spark generation fallback ({e}); using curated default sparks.")

        if not sparks:
            second_spark = (
                {
                    "id": f"spark_{int(time.time())}_2",
                    "title": "Why Air-Cooled Engines Hate City Traffic",
                    "category": "royal_enfield",
                    "target_platform": "Instagram, Facebook & WhatsApp Story",
                    "concept": "Thermal oil degradation during stop-and-go rides and why viscosity checks matter before weekend cruising.",
                    "surprise_factor": "Small maintenance habits quietly double single-cylinder longevity.",
                    "suggested_action": "festival",
                    "full_prompt": "Workshop care insight: thermal oil viscosity in stop-and-go traffic for air-cooled motorcycles.",
                }
                if include_auto
                else {
                    "id": f"spark_{int(time.time())}_2",
                    "title": "Why 20 Minutes of Boredom Resets Dopamine",
                    "category": "health_science",
                    "target_platform": "YouTube Shorts (EN, HI, GU)",
                    "concept": "Educational breakdown of tonic vs phasic dopamine baselines: constant scrolling raises the stimulation threshold, making real work feel physically painful.",
                    "surprise_factor": "Strategic low-stimulation pauses restore motivation faster than pushing harder with caffeine.",
                    "suggested_action": "shorts",
                    "full_prompt": "Educational neuroscience summary: how short periods of low-stimulation boredom help recalibrate everyday focus and dopamine baseline.",
                }
            )
            sparks = [
                {
                    "id": f"spark_{int(time.time())}_1",
                    "title": "The Trap of Waiting Until You Feel Ready",
                    "category": "mindset",
                    "target_platform": "YouTube Shorts (EN, HI, GU)",
                    "concept": "Action generates momentum more reliably than emotion. Small physical steps break hesitation loops before overthinking escalates.",
                    "surprise_factor": "Waiting for motivation is often the brain conserving energy rather than a lack of willpower.",
                    "suggested_action": "shorts",
                    "full_prompt": "Why waiting until you feel ready keeps you stuck: how small physical actions trigger momentum and focus.",
                },
                second_spark,
                {
                    "id": f"spark_{int(time.time())}_3",
                    "title": "Why Eagles Never Fight Crows on the Ground",
                    "category": "nature_metaphor",
                    "target_platform": "YouTube Shorts & 16:9 Essay",
                    "concept": "When provoked by smaller birds, an eagle simply climbs higher until thin air ends the conflict automatically.",
                    "surprise_factor": "Reframes Stoic emotional restraint as strategic altitude instead of passive weakness.",
                    "suggested_action": "shorts",
                    "full_prompt": "Nature metaphor meets Stoicism: why rising above distractions beats arguing with every critic.",
                },
            ]

        journal["active_sparks"] = sparks
        journal["creative_score"] = journal.get("creative_score", 140) + 15
        lvl, name = self.get_level_info(journal["creative_score"])
        journal["evolution_level"] = lvl
        journal["level_name"] = name
        journal["last_evolution_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.save_journal(journal)

        logger.info(f"✨ [Creative Brain] Formulated {len(sparks)} fresh surprise sparks. Evolution Level: {name}")
        return sparks

    # --------------------------------------------------------------------------
    # 3. SELF-EVOLUTION & FORMULA MUTATION
    # --------------------------------------------------------------------------
    def evolve_creative_formulas(self) -> Dict[str, Any]:
        """
        Periodically mutates hook templates and narrative rhythms.
        Advances creative score and persists structured insights consumed by ScriptGenerator/GrowthEngine.
        """
        journal = self.load_journal()
        journal["creative_score"] = journal.get("creative_score", 140) + 5
        lvl, name = self.get_level_info(journal["creative_score"])
        journal["evolution_level"] = lvl
        journal["level_name"] = name
        journal["breakthroughs_discovered"] = journal.get("breakthroughs_discovered", 3) + 1
        journal["last_evolution_time"] = time.strftime("%Y-%m-%d %H:%M:%S")

        new_hooks = [
            "The 10-Second Physical Contrast (Instantly jolts viewer attention with an undeniable comparison)",
            "The Hidden Cost Protocol (Reveals the silent daily tax of a seemingly harmless habit)",
            "The Epictetus Cold-Truth Test (Reframes an everyday irritation through Stoic control)",
            "The Deep-Root Bamboo Rule (Highlights invisible preparation before sudden breakthroughs)",
            "The Research-Backed Reframe (Opens with a surprising behavioral finding in plain language)",
        ]
        hooks_list = journal.setdefault("mutated_hook_formulas", [])
        chosen = random.choice(new_hooks)
        if chosen not in hooks_list:
            hooks_list.append(chosen)
            if len(hooks_list) > 6:
                hooks_list.pop(0)

        archetype_pool = [
            "Historical Parable",
            "Myth-Bust",
            "Tier/Ranking",
            "Protocol Breakdown",
            "Nature Parallel",
            "Direct Consequence Story",
            "Seamless Loop Paradox",
        ]
        arch_list = journal.setdefault("mutated_narrative_archetypes", [])
        cand_arch = random.choice(archetype_pool)
        if cand_arch not in arch_list:
            arch_list.append(cand_arch)
            if len(arch_list) > 6:
                arch_list.pop(0)

        try:
            from growth.growth_engine import GrowthEngine
            GrowthEngine().evolve_channel_strategy(force=False, cache_hours=4.0)
        except Exception as e:
            logger.debug(f"GrowthEngine pulse notice: {e}")

        if not journal.get("active_sparks"):
            self.generate_surprise_sparks(force_refresh=True)
            journal = self.load_journal()
        else:
            self.save_journal(journal)

        return journal

    # --------------------------------------------------------------------------
    # 4. 1-CLICK SURPRISE IDEA EXECUTION
    # --------------------------------------------------------------------------
    def execute_spark_idea(self, spark_id: str) -> Dict[str, Any]:
        """
        Executes a surprise idea on demand:
        Finds the idea in active sparks, routes to YouTube Shorts (or Social Campaign if explicitly automotive),
        and logs it in the executed history.
        """
        journal = self.load_journal()
        active = journal.get("active_sparks", [])

        target_spark = None
        for s in active:
            if s.get("id") == spark_id:
                target_spark = s
                break

        if not target_spark:
            if active:
                target_spark = active[0]
            else:
                sparks = self.generate_surprise_sparks(force_refresh=True)
                target_spark = sparks[0]

        logger.info(f"🚀 [Creative Brain] Executing Surprise Spark: '{target_spark.get('title')}'")

        action_type = target_spark.get("suggested_action", "shorts")
        full_prompt = target_spark.get("full_prompt") or target_spark.get("title")

        journal["active_sparks"] = [s for s in active if s.get("id") != target_spark.get("id")]
        executed_entry = {
            **target_spark,
            "executed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        journal.setdefault("executed_sparks_history", []).append(executed_entry)
        journal["creative_score"] = journal.get("creative_score", 140) + 25
        lvl, name = self.get_level_info(journal["creative_score"])
        journal["evolution_level"] = lvl
        journal["level_name"] = name
        self.save_journal(journal)

        if action_type == "festival" or "royal_enfield" in target_spark.get("category", ""):
            def _run_re():
                try:
                    from syndication.festival_agent import FestivalSocialAgent
                    agent = FestivalSocialAgent()
                    agent.run_festival_campaign(force_upload=True)
                except Exception as e:
                    logger.error(f"Error executing automotive surprise spark: {e}", exc_info=True)
            threading.Thread(target=_run_re, daemon=True).start()
        else:
            def _run_shorts():
                try:
                    from agent import YouTubeAgent
                    agent = YouTubeAgent()
                    agent.run_trilingual(topic=full_prompt, dry_run=False)
                except Exception as e:
                    logger.error(f"Error executing Shorts surprise spark: {e}", exc_info=True)
            threading.Thread(target=_run_shorts, daemon=True).start()

        # Route desktop notification through growth.notifier (no raw notify-send)
        try:
            from growth.notifier import notifier
            notifier.send(
                "💡 Creative Spark Engaged!",
                f"Now producing: '{target_spark.get('title')}'",
                urgency="normal",
            )
        except Exception as e:
            logger.debug(f"Spark notification notice: {e}")

        return {
            "status": "OK",
            "message": f"Successfully launched creative execution for: '{target_spark.get('title')}'",
            "spark": target_spark,
        }

