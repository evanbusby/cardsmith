# Learning science behind Recall

Recall turns a source into a *program*, not a pile of flashcards. This page maps each design principle to the code that
implements it and to the research that motivates it. Findings are described conservatively: effect sizes vary with
material, learner, and test, and a lab result is not a guarantee for your situation (see [Limitations](#limitations)).

| # | Principle | Where it lives | Research motivating it |
|---|-----------|----------------|------------------------|
| 1 | **Advance organizer**: a one-page big picture before any cards | `prompts.overview_prompt`, `pipeline.build_deck` (overview step), `study_cli.show_overview`, web "Overview" tab | Ausubel (1960) proposed advance organizers to give learners a framework for new material; later evidence is mixed but generally mildly positive. |
| 2 | **Prerequisite-aware concept map** | `conceptmap.topological_order` (cycle-safe), `conceptmap.assign_units`, `pipeline.extract_concepts` (map-reduce) | A design choice grounded in cognitive-load reasoning (Sweller, 1988): novices cope poorly when new ideas depend on ideas they do not yet hold. |
| 3 | **Pretesting** | `prompts.cards_prompt` (pretests), `engine.intro` / `log_pretest`, `study_cli.show_intro`, web intro | Kornell, Hays & Bjork (2009) and Richland, Kornell & Kao (2009) found that unsuccessful attempts before instruction can improve later learning of the answers. |
| 4 | **Retrieval practice** (answer hidden until an attempt) | `engine.reveal` / `engine.answer` (grading refused before an attempt), `study_cli._attempt`, `webserver.App.reveal` (prompt payload never contains the answer) | Roediger & Karpicke (2006): taking a test on material produced better long-term retention than restudying it. Dunlosky et al. (2013) rate practice testing as high utility. |
| 5 | **Spaced repetition** (FSRS-style) | `scheduler.py` (stability, difficulty, retrievability, learning steps) | Cepeda et al. (2006) reviewed distributed practice and found benefits of spacing, with the best gap depending on how long the material must be retained. The model follows the published FSRS description (open-spaced-repetition project). |
| 6 | **Generation and elaboration** (why/how, explain-it-yourself) | card types `elaborate` and `explain` (`prompts._CARD_RULES`, `presentation`, key-point self-grading in `study_cli._grade`) | Chi et al. (1989) found that students who generated self-explanations while studying examples learned more; Dunlosky et al. (2013) rate elaborative interrogation and self-explanation as moderate utility. |
| 7 | **Worked examples, then fading** | `Concept.worked_example`, card types `faded` and `problem` (`prompts.cards_prompt`), lesson display in `show_intro` / web intro | Sweller & Cooper (1985) found worked examples helped novices in algebra; Renkl, Atkinson, Maier & Staley (2002) found gradual fading helped; Kalyuga et al. (2003) describe the expertise-reversal effect, so this is aimed at novices. |
| 8 | **Examples, non-examples, discrimination** | `Concept.example` / `non_example`, card type `discriminate` (`validation.validate_card` requires options) | Rohrer (2012) argues that contrasting similar concepts helps learners tell them apart; the example/non-example structure is a standard instructional-design practice. |
| 9 | **Interleaving** | `session.interleave`, `session.plan_study_queue`, `engine.start_quiz` | Rohrer & Taylor (2007) found that mixed practice of maths problems improved later test performance relative to blocked practice, despite feeling harder. Evidence is strongest for problem types and visually similar categories. |
| 10 | **Mastery gating** | `mastery.py`, `engine.unit_statuses` | Bloom (1968) described mastery learning: advance only after demonstrating command of the previous unit. The stability threshold and fraction are configurable heuristics, not research-derived constants. |
| 11 | **Confidence ratings and immediate feedback** | confidence prompt in `study_cli._attempt` and the web UI; `scheduler.HIGH_CONFIDENCE_LAPSE_FACTOR`, `CardState.hypercorrect`, priority in `session.plan_study_queue`; misconception text in `_after_feedback` | Butterfield & Metcalfe (2001) found that errors made with high confidence were more likely to be corrected on retest ("hypercorrection"). The size of the extra stability penalty is a design choice. |
| 12 | **Atomic cards** | `validation.validate_card` (rejects compound, list, yes/no, answer-in-question, ambiguous, multi-cloze), enforced in `pipeline.vet_cards` | Wozniak's "minimum information principle" ("Twenty rules of formulating knowledge", 1999) is practitioner guidance rather than experimental evidence. |
| 13 | **Dual coding** | `Concept.visual` sketch prompts, `conceptmap.to_mermaid` | Paivio's dual coding theory (e.g. *Mental Representations*, 1986) and Mayer's multimedia-learning work motivate pairing verbal and visual representations; evidence for self-drawn sketches specifically is more limited. |
| 14 | **Cumulative review, short sessions** | `engine.start_study` (time cap, daily new limit), `engine.summary` (weak concepts, due tomorrow), `quiz` via `engine.start_quiz` | Spacing and cumulative review follow from the distributed-practice literature (Cepeda et al., 2006). The 20-minute default is a usability choice, not an experimental optimum. |
| 15 | **Leech handling** | `engine.answer` (flags at `leech_threshold` lapses), `leech.repair_leech`, `prompts.leech_prompt` | Practitioner convention from spaced-repetition software rather than a research finding. |
| 16 | **Grounding and honesty** | `validation.SourceIndex` / `check_grounding`, `pipeline.vet_cards`, `export.label_for`, UI banner | Not a learning technique: it limits the risk that a language model teaches you something false. |

## How the scheduler is built

`scheduler.py` is an independent implementation written from the published description of the FSRS memory model: a
power-law forgetting curve `R = (1 + F·t/S)^-0.5` with `F = 19/81` so that `R(S, S) = 0.9`, stability growth after
success that shrinks with higher difficulty, higher current stability and higher retrievability, and a separate
post-lapse stability formula. It does not copy any GPL code. The default weights are the FSRS-4.5 defaults as recalled
by the author and **have not been verified against the reference implementation or fitted to any learner**. Every review
is stored in full (`reviews` table, including stability/difficulty before and after) so the weights can be re-fit or the
history audited later.

## Limitations

- **Effect sizes vary.** Results in the cited studies depend on the material, the learners, the retention interval, and
  how learning is measured. Many are laboratory studies with university students.
- **There is no single proven "fastest" method.** The techniques here have reasonably good support individually
  (Dunlosky et al., 2013, is the usual starting point), but the combination implemented in this tool has not been
  evaluated as a whole.
- **Output quality depends on the source and the model.** Concept maps, prerequisites, lessons, misconception notes and
  worked examples are written by a language model. Grounding checks catch invented *excerpts*, not every wrong
  inference; atomicity checks are heuristics and will miss some bad cards and reject some good ones.
- **Topic-only mode is not grounded.** Everything is model-generated and may be wrong or out of date; the UI and every
  export say so.
- **Parameters are defaults, not findings.** Learning steps, the unit size, mastery thresholds, the leech threshold, the
  daily new-card limit and the hypercorrection penalty are reasonable defaults chosen for usability.
- **Verify important facts** against a primary source, especially for medical, legal, financial or safety topics.

## References

- Ausubel, D. P. (1960). The use of advance organizers in the learning and retention of meaningful verbal material. *Journal of Educational Psychology*, 51(5).
- Bjork, R. A. (1994). Memory and metamemory considerations in the training of human beings. In *Metacognition: Knowing about knowing*. MIT Press. See also Bjork, E. L., & Bjork, R. A. (2011), Making things hard on yourself, but in a good way: Creating desirable difficulties to enhance learning.
- Bloom, B. S. (1968). Learning for mastery. *Evaluation Comment*, 1(2).
- Butterfield, B., & Metcalfe, J. (2001). Errors committed with high confidence are hypercorrected. *Journal of Experimental Psychology: Learning, Memory, and Cognition*, 27(6).
- Cepeda, N. J., Pashler, H., Vul, E., Wixted, J. T., & Rohrer, D. (2006). Distributed practice in verbal recall tasks: A review and quantitative synthesis. *Psychological Bulletin*, 132(3).
- Chi, M. T. H., Bassok, M., Lewis, M. W., Reimann, P., & Glaser, R. (1989). Self-explanations: How students study and use examples in learning to solve problems. *Cognitive Science*, 13(2).
- Dunlosky, J., Rawson, K. A., Marsh, E. J., Nathan, M. J., & Willingham, D. T. (2013). Improving students' learning with effective learning techniques. *Psychological Science in the Public Interest*, 14(1).
- Kalyuga, S., Ayres, P., Chandler, P., & Sweller, J. (2003). The expertise reversal effect. *Educational Psychologist*, 38(1).
- Kornell, N., Hays, M. J., & Bjork, R. A. (2009). Unsuccessful retrieval attempts enhance subsequent learning. *Journal of Experimental Psychology: Learning, Memory, and Cognition*, 35(4).
- Paivio, A. (1986). *Mental Representations: A Dual Coding Approach*. Oxford University Press.
- Renkl, A., Atkinson, R. K., Maier, U. H., & Staley, R. (2002). From example study to problem solving: Smooth transitions help learning. *Journal of Experimental Education*, 70(4).
- Richland, L. E., Kornell, N., & Kao, L. S. (2009). The pretesting effect: Do unsuccessful retrieval attempts enhance learning? *Journal of Experimental Psychology: Applied*, 15(3).
- Roediger, H. L., & Karpicke, J. D. (2006). Test-enhanced learning: Taking memory tests improves long-term retention. *Psychological Science*, 17(3).
- Rohrer, D. (2012). Interleaving helps students distinguish among similar concepts. *Educational Psychology Review*, 24(3).
- Rohrer, D., & Taylor, K. (2007). The shuffling of mathematics problems improves learning. *Instructional Science*, 35(6).
- Sweller, J. (1988). Cognitive load during problem solving: Effects on learning. *Cognitive Science*, 12(2).
- Sweller, J., & Cooper, G. A. (1985). The use of worked examples as a substitute for problem solving in learning algebra. *Cognition and Instruction*, 2(1).
- Wozniak, P. (1999). Twenty rules of formulating knowledge. supermemo.com.
- The FSRS algorithm description, maintained by the open-spaced-repetition project.
