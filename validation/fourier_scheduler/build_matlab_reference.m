function build_matlab_reference(lookupFile, outputFile)
% Export independent interp2 comparisons from the archived validated tables.
p = load(lookupFile, 'schedules');
A = p.schedules.LP3.fundamentalAmplitude_rad;
Z = p.schedules.LP3.excitationAmplitude_mm;
assert(isequal(A, p.schedules.LP5.fundamentalAmplitude_rad));
assert(isequal(Z, p.schedules.LP5.excitationAmplitude_mm));
av = sort([A (A(1:end-1)+A(2:end))/2 0 A(1)/2 A(end)+0.1]);
zv = sort([Z (Z(1:end-1)+Z(2:end))/2]);
assert(~isfile(outputFile), 'Reference output already exists');
f = fopen(outputFile, 'w');
assert(f >= 0, 'Cannot create reference output');
cleanup = onCleanup(@() fclose(f));
fprintf(f, 'mode,amplitude_rad,stroke_mm,clamped,c1,c3,c5,c7,c9\n');
for mode = [3 5]
    if mode == 3
        C = p.schedules.LP3.physicalCoefficients_mm;
    else
        C = p.schedules.LP5.physicalCoefficients_mm;
    end
    for a = av
        for z = zv
            c = zeros(1,5);
            clamped = false;
            if z > 1e-6
                aa = min(A(end), max(A(1), a));
                clamped = aa ~= a;
                for h = 1:mode
                    c(h) = interp2(Z, A, C(:,:,h), z, aa, 'linear');
                end
            end
            fprintf(f, '%d,%.17g,%.17g,%d,%.17g,%.17g,%.17g,%.17g,%.17g\n', ...
                mode, a, z, clamped, c);
        end
    end
end
end
