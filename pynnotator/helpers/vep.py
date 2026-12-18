"""VEP annotation with the local ``vep`` binary and an offline cache.

This is the default. Nothing leaves the machine: VEP runs with ``--offline``
and there is no fallback to Ensembl's public database. The Ensembl REST
annotator (``helpers/vep_rest.py``) is only used when ``vep: mode: rest`` is
set in config.yaml.
"""
import argparse
import os
import shlex
import subprocess
from datetime import datetime

from pynnotator import settings

toolname = 'vep'


class Vep(object):
    def __init__(self, args=None):

        self.args = args
        self.ucsc_build = getattr(args, 'build', None) or 'hg38'
        self.build = 'GRCh38' if self.ucsc_build == 'hg38' else 'GRCh37'

        self.vcffile = args.vcf_file
        self.filename = os.path.splitext(os.path.basename(str(self.vcffile)))[0]

        vep_bin = os.path.join(settings.vep_dir, 'vep')
        self.vep_cmd = 'vep' if os.path.exists(os.path.join('/usr/bin', 'vep')) or os.path.exists(
            os.path.join('/usr/local/bin', 'vep')) or not os.path.exists(vep_bin) else vep_bin

        if not os.path.exists('vep'):
            os.makedirs('vep')

    def run(self):
        tstart = datetime.now()
        print(tstart, 'Starting VEP annotation: ', self.build, self.vcffile)
        result = self.annotate()
        tend = datetime.now()
        print(tend, 'Finished VEP annotation, it took: ', tend - tstart)
        return result

    def annotate(self):
        cmd = [
            self.vep_cmd,
            '-i', self.vcffile,
            '--format', 'vcf',
            '-o', 'vep/vep.output.vcf', '--vcf', '--force_overwrite',
            '--assembly', self.build,
            '--no_progress',
            '--numbers',
            '--biotype',
            '--total_length',
            '--pick',
            '--canonical',
            '--check_existing',
            '--af_gnomade',
            '--af_gnomadg',
            '--symbol',
            '--fork', str(settings.vep_cores),
        ]

        # SIFT/PolyPhen only when the cache advertises support (info.txt).
        cache_has_sift = False
        cache_has_polyphen = False
        if settings.vep_cache_dir and os.path.exists(settings.vep_cache_dir):
            try:
                info_paths = []
                base = settings.vep_cache_dir
                for sub in os.listdir(base):
                    sp = os.path.join(base, sub)
                    if os.path.isdir(sp):
                        for v in os.listdir(sp):
                            ip = os.path.join(sp, v, 'info.txt')
                            if os.path.exists(ip):
                                info_paths.append(ip)
                for ip in info_paths:
                    with open(ip) as fh:
                        for line in fh:
                            if line.startswith('sift\t') and 'b' in line.lower():
                                cache_has_sift = True
                            if line.startswith('polyphen\t') and 'b' in line.lower():
                                cache_has_polyphen = True
            except OSError:
                pass
        if cache_has_sift:
            cmd += ['--sift', 'b']
        if cache_has_polyphen:
            cmd += ['--polyphen', 'b']

        if not (settings.vep_cache_dir and os.path.exists(settings.vep_cache_dir)):
            # No silent '--database' fallback: that would query Ensembl's public servers.
            raise RuntimeError('VEP cache not found (vep.cache_dir = %r). Install the cache, '
                               'or set vep.mode: rest in config.yaml to use Ensembl REST '
                               'explicitly.' % settings.vep_cache_dir)
        assembly_cache = os.path.join(settings.vep_cache_dir, 'homo_sapiens',
                                      '%s_%s' % (settings.vep_release, self.build))
        if not os.path.isdir(assembly_cache):
            # Fail before VEP with a message that names the problem (VEP's own is buried in vep.log).
            raise RuntimeError('No VEP cache for %s (expected %s): this server cannot annotate %s VCFs '
                               'until that cache is installed.' % (self.build, assembly_cache, self.build))
        cmd += ['--cache', '--dir', settings.vep_cache_dir, '--offline']

        for plugin in settings.vep_plugins:
            cmd += ['--plugin', plugin]

        if settings.gnomad_file and os.path.exists(settings.gnomad_file):
            cmd += ['--custom', '%s,gnomad,vcf,exact,0,AF,AF_popmax,AF_male,AF_female' % settings.gnomad_file]

        clinvar = settings.clinvar_for(self.ucsc_build)
        if clinvar and os.path.exists(clinvar):
            cmd += ['--custom', '%s,clinvar,vcf,exact,0,CLNSIG,CLNREVSTAT,CLNDN' % clinvar]
        else:
            print('No ClinVar file configured for %s; skipping ClinVar annotation' % self.ucsc_build)

        # chr-prefix synonyms so UCSC-style chrN matches Ensembl numeric cache
        _syn = os.path.join(settings.vep_cache_dir, 'chr_synonyms.txt') if settings.vep_cache_dir else None
        if _syn and os.path.exists(_syn):
            cmd += ['--synonyms', _syn]

        print('Running VEP:', ' '.join(shlex.quote(str(c)) for c in cmd))
        vep_base = os.path.join(settings.libs_dir, 'vep')
        perl5_paths = [
            os.path.join(vep_base, 'perl5'),
            os.path.join(settings.vep_dir, 'modules'),
        ]
        env = os.environ.copy()
        existing = env.get('PERL5LIB', '')
        env['PERL5LIB'] = ':'.join(perl5_paths + ([existing] if existing else []))
        with open('vep/vep.log', 'w') as log:
            p = subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)

        if p != 0:
            # Fail loudly: continuing would produce an "annotated" file without CSQ.
            raise RuntimeError('VEP exited with code %s; see vep/vep.log' % p)

        result = 'vep/vep.output.vcf'
        try:
            subprocess.check_call(['bcftools', 'sort', '-o', 'vep/vep.output.sorted.vcf', result])
            os.remove(result)
            result = 'vep/vep.output.sorted.vcf'
        except (subprocess.CalledProcessError, OSError):
            print('bcftools sort not available, using unsorted VEP output')

        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Annotate a VCF File with VEP.')
    parser.add_argument('-i', dest='vcffile', required=True, metavar='example.vcf', help='a VCF file to be annotated')
    parser.add_argument('-b', dest='build', default='hg38', help='Genome build (hg19 or hg38)')
    args = parser.parse_args()
    vep = Vep(args)
    vep.run()
