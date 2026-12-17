import argparse
import os
import re
import shlex
import subprocess
from datetime import datetime
from subprocess import call


toolname = 'sanity_check'

# Header lines that mark a genomic VCF (gVCF): GATK/DRAGEN declare the
# <NON_REF> symbolic allele, bcftools/DeepVariant use <*>, and GATK writes
# ##GVCFBlock bands.
GVCF_HEADER_MARKERS = ('##ALT=<ID=NON_REF', '##ALT=<ID=*', '##GVCFBlock')

# Drop reference blocks, strip the unobserved <NON_REF>/<*> allele from real
# variant lines (bcftools keeps AD/PL consistent), then drop records left with
# no ALT (hom-ref and no-call genotypes). Works with bcftools >= 1.10.
GVCF_STRIP = (
    'set -o pipefail; bcftools view -e \'N_ALT=1 && (ALT="<NON_REF>" || ALT="<*>")\' {src} -Ou'
    ' | bcftools view --trim-alt-alleles -Ou'
    ' | bcftools view -e \'ALT="."\' -Ov -o {dst}'
)


def is_gvcf(vcf_file, max_header_lines=10000):
    """True if the VCF header declares gVCF reference blocks."""
    with open(vcf_file, errors='replace') as fh:
        for i, line in enumerate(fh):
            if not line.startswith('##') or i >= max_header_lines:
                return False
            if line.startswith(GVCF_HEADER_MARKERS):
                return True
    return False


def _undeclared_tags(vcf_file):
    """INFO/FORMAT tags used by records but missing from the header.

    Returns {('INFO'|'FORMAT', tag): is_flag}. htslib marks a record that uses
    an undeclared tag as broken, and cyvcf2's Writer then refuses it, so the
    var_type step died after writing only the header (2026-11, sample 43: a
    pre-annotated GATK/SnpSift VCF using DB, VARTYPE, p3_1000G_OLD_VARIANT).
    """
    declared = {'INFO': set(), 'FORMAT': set()}
    used = {}
    with open(vcf_file, errors='replace') as fh:
        for line in fh:
            if line.startswith('##'):
                m = re.match(r'##(INFO|FORMAT)=<ID=([^,>]+)', line)
                if m:
                    declared[m.group(1)].add(m.group(2))
                continue
            if line.startswith('#'):
                continue
            cols = line.rstrip('\n').split('\t', 9)
            if len(cols) > 7 and cols[7] not in ('', '.'):
                for kv in cols[7].split(';'):
                    if not kv:
                        continue
                    key, has_value = kv.split('=', 1)[0], '=' in kv
                    if key not in declared['INFO']:
                        k = ('INFO', key)
                        used[k] = used.get(k, True) and not has_value
            if len(cols) > 8:
                for key in cols[8].split(':'):
                    if key and key not in declared['FORMAT']:
                        used[('FORMAT', key)] = False
    return used


def declare_missing_tags(vcf_file, out_file):
    """Copy vcf_file to out_file with header lines for undeclared INFO/FORMAT tags.

    Returns the list of tags added; writes nothing when there are none.
    """
    missing = _undeclared_tags(vcf_file)
    if not missing:
        return []
    lines = []
    for (kind, key), is_flag in sorted(missing.items()):
        number, vtype = ('0', 'Flag') if is_flag else ('.', 'String')
        lines.append('##%s=<ID=%s,Number=%s,Type=%s,Description="Undeclared in input VCF; added by pynnotator">\n'
                     % (kind, key, number, vtype))
    with open(vcf_file, errors='replace') as src, open(out_file, 'w') as dst:
        for line in src:
            if lines and line.startswith('#CHROM'):
                dst.writelines(lines)
                lines = []
            dst.write(line)
    print('Declared tags missing from the VCF header:', ', '.join('%s/%s' % k for k in sorted(missing)))
    return sorted(missing)


class Sanity_check(object):
    def __init__(self, vcf_file=None):

        self.vcf_file = vcf_file
        self.filename = os.path.splitext(os.path.basename(str(vcf_file)))[0]

        if not os.path.exists('sanity_check'):
            os.makedirs('sanity_check')

    def run(self):

        tstart = datetime.now()
        print(tstart, 'Starting sanity_check: ', self.vcf_file)
        self.check()
        tend = datetime.now()
        print(tend, 'Finished sanity_check, it took: ', tend - tstart)

    def strip_gvcf(self, src):
        """Reduce a gVCF to its variant records.

        A whole-genome gVCF is mostly reference blocks; VEP skips each one with
        a warning and needs days (2026-12: 3.2 GB upload, 5% done after 32 h,
        then wedged the host in swap). The variant-only file is ~10x smaller.
        """
        dst = 'sanity_check/variants_only.vcf'
        cmd = GVCF_STRIP.format(src=shlex.quote(src), dst=dst)
        print('gVCF detected; stripping reference blocks:', cmd)
        subprocess.run(cmd, shell=True, check=True, executable='/bin/bash')
        return dst

    def check(self):
        out = 'sanity_check/sorted.vcf'
        src = self.vcf_file
        tmp_files = []
        # Before anything htslib-based (bcftools, cyvcf2) reads the file.
        declared = 'sanity_check/declared.vcf'
        if declare_missing_tags(src, declared):
            src = declared
            tmp_files.append(declared)
        if is_gvcf(src):
            src = self.strip_gvcf(src)
            tmp_files.append(src)
        call('vcf-sort %s > %s' % (shlex.quote(src), out), shell=True)
        for path in tmp_files:
            os.remove(path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Sanity Check a VCf File')
    parser.add_argument('-i', dest='vcf_file', required=True, metavar='example.vcf', help='a VCF file to be annotated')
    args = parser.parse_args()
    sanity_check = Sanity_check(args.vcf_file)
    sanity_check.run()
