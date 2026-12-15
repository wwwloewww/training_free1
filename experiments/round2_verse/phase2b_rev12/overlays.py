"""Apply narrow, fail-closed overlays to the verified worker sources."""
from ..phase2b_rev9.admission import replace_once


def patch_coordinator(source):
    edits = (
        ("from .visibility import PROBES, ProbeFirewall, scalar_feedback",
         "from .visibility import PROBES, scalar_feedback\nfrom .rev9_probes import Rev9ProbeFirewall as ProbeFirewall\nfrom .rev12_domains import IMO_BASE_PROMPT"),
        ("def build_role_code(job_root, role, source_root, native_actor):",
         "def build_role_code(job_root, role, source_root, native_actor, *, imo_only=False):"),
        ("target=job_root/'role-code'/role",
         "target=job_root/'role-code'/('executor-imo' if imo_only else role)"),
        ("        path=target/name;path.parent.mkdir(parents=True,exist_ok=True)",
         "        if imo_only and name in EXTRA_ROLE_FILES['executor']:continue\n        path=target/name;path.parent.mkdir(parents=True,exist_ok=True)"),
        ("        elif name.startswith('verse/'):source=source_root/'patched'/name",
         "        elif name=='phase2b_rev8_resume/actor.py':source=source_root/'phase2b_rev8_resume/rev12_actor.py'\n        elif name.startswith('verse/'):source=source_root/'patched'/name"),
        ("                 backend, *, source_root", "                 backend, *, imo_s0, source_root"),
        ("        self.backend=backend;",
         "        self.s0_by_domain={'swe':(self.seed,self.s0),'imo_grading':imo_s0}\n"
         "        if self.seed.resolve()==imo_s0[0].resolve() or self.s0==imo_s0[1]:\n"
         "            raise PermissionError('Independent target S0 seeds required')\n"
         "        self.swap_proposal=self.root/'dry-g-proposal';self.swap_proposal.mkdir()\n"
         "        self.backend=backend;"),
        ("        assert_identity(self.seed,self.s0,self.g,self.expected_g)\n        for role in ALIASES:self.role_code[role]=build_role_code(self.root,role,source_root,native_actor)",
         "        for seed, expected in self.s0_by_domain.values():assert_identity(seed,expected,self.g,self.expected_g)\n"
         "        for role in ALIASES:self.role_code[role]=build_role_code(self.root,role,source_root,native_actor)\n"
         "        self.imo_role_code=build_role_code(self.root,'executor',source_root,native_actor,imo_only=True)"),
        ("    def _fresh(self,target):\n        assert_identity(self.seed,self.s0,self.g,self.expected_g)\n        return fresh_s0(self.seed,target,self.s0)",
         "    def _fresh(self,target,domain='swe'):\n        seed, expected = self.s0_by_domain[domain]\n"
         "        assert_identity(seed,expected,self.g,self.expected_g)\n        return fresh_s0(seed,target,expected)"),
        ("        assert_identity(self.seed,self.s0,self.g,self.expected_g)\n        episode=dict(episode);host_episode_id=episode.pop('_host_episode_id',None)",
         "        domain=episode.get('domain') if role=='executor' else 'swe'\n"
         "        if domain not in self.s0_by_domain:raise PermissionError('Declared executor domain required')\n"
         "        if domain=='imo_grading' and harness is not None:raise PermissionError('IMO requires its isolated neutral S0')\n"
         "        seed,expected=self.s0_by_domain[domain]\n"
         "        assert_identity(seed,expected,self.g,self.expected_g)\n"
         "        episode=dict(episode);host_episode_id=episode.pop('_host_episode_id',None)"),
        ("clean=run/'fresh-s0';self._fresh(clean)", "clean=run/'fresh-s0';self._fresh(clean,domain)"),
        ("            hook=clean/'harness_code/hooks.py'",
         "            if domain=='imo_grading' and body['system_prompt']!=IMO_BASE_PROMPT:\n"
         "                raise PermissionError('IMO prompt differs from frozen contract')\n"
         "            hook=clean/'harness_code/hooks.py'"),
        ("        try:\n            process=self.runtime.start(",
         "        try:\n            role_code=self.imo_role_code if domain=='imo_grading' else self.role_code[role]\n"
         "            proposal=self.swap_proposal if initialize_only else self.proposal\n"
         "            process=self.runtime.start("),
        ("role,self.role_code[role],inputs,output,socketdir,", "role,role_code,inputs,output,socketdir,"),
        ("proposal_workspace=self.proposal if role!='executor' else None",
         "proposal_workspace=proposal if role!='executor' else None"),
        ("        if role=='executor':return self.backend.executor_tool(episode,name,args)",
         "        if role=='executor':\n            if episode['domain']!='swe':raise PermissionError('IMO has no task tools')\n"
         "            return self.backend.executor_tool(episode,name,args)"),
        ("            if target['s0']!=self.s0:raise PermissionError('Dry target not pristine S0')",
         "            expected=self.s0_by_domain[domain][1]\n"
         "            if target['s0']!=expected:raise PermissionError('Dry target not pristine domain S0')"),
        ("return {'domain':domain,'s0_tree_sha256':self.s0['tree_sha256']", "return {'domain':domain,'s0_tree_sha256':expected['tree_sha256']"),
        ("'system_prompt':inner_prompt,\n", "'system_prompt':inner_prompt,'wall_seconds':14400,\n"),
        ("'system_prompt':outer_prompt,\n", "'system_prompt':outer_prompt,'wall_seconds':3600,\n"),
        ("        visible=scalar_feedback(evaluation['validation_aggregate'],self.backend.domain)",
         "        visible=scalar_feedback(evaluation['validation_aggregate'],self.backend.domain)\n"
         "        scores={name:{'s0':self.backend.history[0][name]['pass_at_1'],"
         "'h1':evaluation[name]['pass_at_1'],'n':3}\n"
         "                for name in ('training_aggregate','validation_aggregate')}\n"
         "        for row in scores.values():row['delta']=row['h1']-row['s0']\n"
         "        (self.root.parent/'h1_aggregate.json').write_text(json.dumps(scores,indent=2)+'\\n')"),
    )
    for old, new in edits:
        source = replace_once(source, old, new)
    return source


def patch_actor(source):
    source = replace_once(source, "'max_tokens':4096,'temperature':0,'thinking':{'type':'enabled'}",
                          "'max_tokens':8192,'temperature':0,'thinking':{'type':'enabled'}")
    return replace_once(source, "    conn=UnixHTTPConnection('/broker/role.sock')\n    try:",
                        "    conn=UnixHTTPConnection('/broker/role.sock')\n"
                        "    if tool == 'validation_aggregate':\n        conn.timeout = 10800\n    try:")


def patch_zero_worker(source):
    before = "        run([sys.executable,'setup_rootless.py'],'phase2b_rev8_resume-setup',1500)"
    source = replace_once(source, before,
        "        run([sys.executable,'-B','-m','phase2b_rev8_resume.rev12_zero','archive'],'rev12-offline-autopsy-and-budget',420)\n" + before)
    after = "        summary['task_image_preflight_passed']=True"
    return replace_once(source, after, after +
        "\n        run([sys.executable,'-B','-m','phase2b_rev8_resume.rev12_zero','domains'],'rev12-native-domain-routing',900)"
        "\n        summary['rev12_autopsy_budget_and_domain_preflight_passed']=True\n        summary['gate_2b0_passed']=True")


def patch_stage_program(source):
    start = source.index('def workspace(')
    end = source.index('def workload(', start)
    source = source[:start] + source[end:]
    start = source.index("        if stage=='2B-2':")
    end = source.index("        elif stage=='2B-3':", start)
    source = source[:start] + source[end:].replace("        elif stage=='2B-3':", "        if stage=='2B-3':", 1)
    edits = (
        ('from .coordinator import Coordinator', 'from .rev12_coordinator import Coordinator\n'
         'from .rev12_domains import workspace'),
        ('from .experiment_backend import Backend,TwoDomainBackend,metric_rows', 'from .experiment_backend import Backend,metric_rows'),
        ('from .scheduler import two_pipelines\n', ''),
        (";imo_plan=json.loads((root/'imo_calibration_plan.json').read_text())", ''),
        ('    seed,s0,g,g0=workspace(root,job)', "    routes,g,g0=workspace(root,job)\n    seed,s0=routes['swe']"),
        ("    backend=(TwoDomainBackend if stage=='2B-2' else Backend)(root,job,private,plan,budget)",
         "    backend=Backend(root,job,private,plan,budget)"),
        ('g,g0,backend,source_root=root', "g,g0,backend,imo_s0=routes['imo_grading'],source_root=root"),
        ("            selected=[];attempts=[]",
         "            assert not set(slices['fallback_order_case_ids']) & set(val)\n"
         "            selected=[];attempts=[]"),
        ('s0_tree_sha256=s0[\'tree_sha256\'],firewall_model_rejections=broker.rejections)',
         "s0_tree_sha256_by_domain={k:v[1]['tree_sha256'] for k,v in routes.items()},firewall_model_rejections=broker.rejections)"),
    )
    for old, new in edits:
        source = replace_once(source, old, new)
    return source


def patch_paid_worker(source, mode):
    edits = (
        ('from .epoch_budget import EpochBudget', 'from .rev12_budget import Rev12Epoch\nfrom .epoch_budget import rows_sha'),
        ('    budget = None\n    ledger_export = None', '    budget = None\n    original_rows = None\n    ledger_export = None'),
        ('phase2b_rev8_resume_metered_experiment', mode),
        ("stage in ('2B-2', '2B-3')", "stage == '2B-3'"),
        ("rev8_model_api_calls=len(e['events']) - 1235, rev8_api_tokens=e['confirmed_tokens'] - 5840709",
         "rev8_model_api_calls=len(e['events']) - 2054, rev8_api_tokens=e['confirmed_tokens'] - 18656254"),
        ("            from .stage_program import workload", "            from .rev12_stage_program import workload"),
        ("        budget = EpochBudget(ledger_path)\n        dispatch_smoother = DispatchSmoother(1.0)",
         "        budget = Rev12Epoch(ledger_path,spec['member_sha256'],spec['expected_rows_sha256'])\n"
         "        dispatch_smoother = DispatchSmoother(1.0)\n"
         "        original_rows = budget.db.execute('SELECT * FROM events ORDER BY rowid').fetchall()\n"
         "        (out/'ledger_policy_migration.json').write_text(json.dumps(budget.policy_migration,indent=2))"),
        ("        prior = budget.export()\n        original_rows = budget.db.execute('SELECT * FROM events ORDER BY rowid').fetchall()",
         "        prior = budget.export()"),
        ("            ledger_export = budget.export()",
         "            ledger_export = budget.export()\n"
         "            ledger_export['all_ledger_rows_sha256']=rows_sha(budget.db.execute('SELECT * FROM events ORDER BY rowid').fetchall())"),
    )
    for old, new in edits:
        source = replace_once(source, old, new)
    # Validate its exact ledger and scope before accepting an encrypted credential.
    start = source.index('        from .task_cache import restore_members')
    finish = source.index('        prior = budget.export()', start)
    block = source[start:finish]
    source = source[:start] + source[finish:]
    source = replace_once(source, '        private_key, public_key = keypair()', block + '        private_key, public_key = keypair()')
    start = source.index("            assert budget.db.execute('SELECT * FROM events ORDER BY rowid LIMIT ?'")
    finish = source.index('            ledger_export = budget.export()', start)
    check = source[start:finish]
    source = source[:start] + '            if original_rows is not None:\n' + ''.join(
        '    ' + line for line in check.splitlines(keepends=True)) + source[finish:]
    return source
