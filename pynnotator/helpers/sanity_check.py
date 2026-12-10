import argparse
import os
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
        if is_gvcf(src):
            src = self.strip_gvcf(src)
        call('vcf-sort %s > %s' % (shlex.quote(src), out), shell=True)
        if src != self.vcf_file:
            os.remove(src)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Sanity Check a VCf File')
    parser.add_argument('-i', dest='vcf_file', required=True, metavar='example.vcf', help='a VCF file to be annotated')
    args = parser.parse_args()
    sanity_check = Sanity_check(args.vcf_file)
    sanity_check.run()
