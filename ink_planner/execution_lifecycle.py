"""Bounded physical lifecycles for the existing offline evidence selector.

These schedules describe measured execution, not source meaning. Resource
identities name physical allocations, so multiple uses of one resident value
do not create extra uploads or allocations. Every price still comes from an
immutable observation of the exact plan, target, workload and bound phase.
"""
import hashlib
import re
from ink_knowledge import canonical

KIND = 'ink-execution-lifecycle-v1'
ROLES = frozenset(('check', 'compile', 'setup', 'convert', 'transfer', 'compute',
                   'dispatch', 'output', 'release', 'teardown'))
REQUIRED = frozenset(('check', 'compile', 'setup', 'compute', 'output', 'teardown'))
DOMAINS = frozenset(('host', 'device'))
MAX_STEPS = 512
MAX_RESOURCES = 256
MAX_PHASES = 4096
MAX_BYTES = 1 << 60


def migration_phase(receipt, baseline, candidate, checked_bridge_phase):
    """Bind a migration price to both physical lifetimes and the checked bridge."""
    if not isinstance(checked_bridge_phase, str) or not checked_bridge_phase:
        raise ValueError('execution migration phase')
    value = dict(source=receipt['variants'][baseline]['binding'],
                 target=receipt['variants'][candidate]['binding'],
                 bridge_phase=checked_bridge_phase)
    return hashlib.sha256(canonical(value)).hexdigest() + ':migration'


def name(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9:_\-.]{1,128}', value)


def names(values):
    if not isinstance(values, list) or len(values) > MAX_RESOURCES or any(not name(v) for v in values) or len(set(values)) != len(values):
        raise ValueError('execution resource references')
    return values


def expand(profile, plans, baseline):
    """Return per-plan measured phases, disclosed buffer peaks and exclusions.

    Buffer peaks are exact for declared physical allocations only. They are not
    process RSS, allocator overhead or an admission proof. Unknown sizes remain
    unknown and cannot satisfy a declared buffer budget. The ordinary selector's
    measured RSS constraint remains separate.
    """
    if not isinstance(profile, dict) or set(profile) != {'schema', 'kind', 'preparation', 'variants', 'buffer_limits'} or type(profile['schema']) is not int or profile['schema'] != 2 or profile['kind'] != KIND:
        raise ValueError('execution lifecycle schema')
    if profile['preparation'] not in ('cold', 'prepared'):
        raise ValueError('execution preparation boundary')
    variants = profile['variants']
    if not isinstance(plans, (list, tuple)) or not 1 <= len(plans) <= 32 or any(not isinstance(p, str) for p in plans) or len(set(plans)) != len(plans):
        raise ValueError('execution plan budget/identities')
    if not isinstance(variants, dict) or not 1 <= len(variants) <= 32 or not set(plans).issubset(variants) or baseline not in plans:
        raise ValueError('execution variant coverage')
    limits = profile['buffer_limits']
    if not isinstance(limits, dict) or set(limits) - DOMAINS or any(type(n) is not int or not 0 <= n <= MAX_BYTES for n in limits.values()):
        raise ValueError('execution buffer limits')
    profiles, details, excluded = {}, {}, {}
    all_phases = set()
    for plan in plans:
        variant = variants[plan]
        if not isinstance(variant, dict) or set(variant) != {'resources', 'steps'}:
            raise ValueError('execution variant schema')
        resources, steps = variant['resources'], variant['steps']
        if not isinstance(resources, dict) or len(resources) > MAX_RESOURCES or not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
            raise ValueError('execution schedule budget')
        for key, resource in resources.items():
            if not name(key) or not isinstance(resource, dict) or set(resource) != {'domain', 'bytes'} or not isinstance(resource['domain'], str) or resource['domain'] not in DOMAINS:
                raise ValueError('execution resource descriptor')
            size = resource['bytes']
            if size is not None and (type(size) is not int or not 0 <= size <= MAX_BYTES):
                raise ValueError('execution allocation size')
        # Bind prices to the whole physical schedule, including retained owners,
        # not only the name of a kernel or conversion routine.
        binding = hashlib.sha256(canonical(dict(preparation=profile['preparation'], **variant))).hexdigest()
        live, allocated, ids, roles, phases = set(), set(), set(), set(), {}
        peak = {d: 0 for d in DOMAINS}
        unknown = set()
        live_bytes = {d: 0 for d in DOMAINS}
        for step in steps:
            if not isinstance(step, dict) or set(step) != {'id', 'role', 'domain', 'phase', 'count', 'uses', 'allocate', 'release'}:
                raise ValueError('execution step schema')
            sid, role, domain = step['id'], step['role'], step['domain']
            if not name(sid) or sid in ids or not isinstance(role, str) or role not in ROLES or not isinstance(domain, str) or domain not in DOMAINS or not name(step['phase']):
                raise ValueError('execution step identity/role/domain')
            ids.add(sid); roles.add(role)
            count = step['count']
            if type(count) is not int or not 0 <= count <= 1_000_000_000:
                raise ValueError('execution step count')
            uses, creates, releases = (names(step[k]) for k in ('uses', 'allocate', 'release'))
            if not count:
                if role not in ('check', 'compile') or profile['preparation'] != 'prepared' or uses or creates or releases:
                    raise ValueError('only prepared checking/compilation may have zero work')
                continue
            if not set(uses).issubset(live) or not set(creates).issubset(resources) or set(creates) & allocated:
                raise ValueError('execution use-before-allocation or repeated allocation')
            if role != 'transfer' and any(resources[r]['domain'] != domain for r in uses):
                raise ValueError('execution missing cross-domain transfer')
            if any(resources[r]['domain'] != domain for r in creates):
                raise ValueError('execution allocation domain')
            if count > 1 and (set(creates) != set(releases)):
                raise ValueError('repeated steps may allocate only private temporary resources')
            if not set(releases).issubset(live | set(creates)):
                raise ValueError('execution release of unavailable resource')
            if any(resources[r]['domain'] != domain for r in releases):
                raise ValueError('execution release domain')
            for r in creates:
                live.add(r); allocated.add(r)
                d, size = resources[r]['domain'], resources[r]['bytes']
                if size is None:
                    unknown.add(d)
                else:
                    live_bytes[d] += size
                    if live_bytes[d] > MAX_BYTES:
                        raise ValueError('execution live allocation byte budget')
                    peak[d] = max(peak[d], live_bytes[d])
            for r in releases:
                live.remove(r)
                if resources[r]['bytes'] is not None:
                    live_bytes[resources[r]['domain']] -= resources[r]['bytes']
            phase = binding + ':' + step['phase']
            if len(phase) > 128:
                raise ValueError('bound execution phase length')
            if phase in phases:
                raise ValueError('execution phases must identify distinct step contexts')
            phases[phase] = count
        if REQUIRED - roles:
            raise ValueError('execution lifecycle omits required boundary roles')
        if live or allocated != set(resources):
            raise ValueError('execution resource leak or unused descriptor')
        all_phases.update(phases)
        if len(all_phases) > MAX_PHASES:
            raise ValueError('execution phase budget')
        for domain, limit in limits.items():
            if domain in unknown:
                excluded[plan] = 'unknown ' + domain + ' buffer size'
            elif peak[domain] > limit:
                excluded[plan] = domain + ' live buffers exceed limit'
        profiles[plan] = phases
        details[plan] = dict(binding=binding, phases=phases,
                             buffer_peak_bytes={d: None if d in unknown else peak[d] for d in sorted(DOMAINS)})
    if baseline in excluded:
        raise ValueError('baseline cannot satisfy execution buffer constraints: ' + excluded[baseline])
    return profiles, dict(variants=details, excluded=excluded, buffer_limits=limits,
                          scope='Bound physical schedule and live transport buffers; offline measurement provenance only, no correctness or profitability authority')
