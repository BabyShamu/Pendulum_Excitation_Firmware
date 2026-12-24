function probe_pll(dataDir, outputFile)
% Compare current chart copies with independent archived Simscape PLL outputs.
files = dir(fullfile(dataDir, '*_samples.csv'));
assert(~isempty(files), 'No archived PLL datasets found.');
results = struct([]);
for f = 1:numel(files)
    input = readtable(fullfile(files(f).folder, files(f).name));
    theta = input.Theta_rad;
    count = numel(theta);
    assert(count > 1 && all(isfinite(theta)), 'Invalid angle data: %s', files(f).name);
    assert(all(abs(input.Time_s - (0:count-1)' * 0.005) < 1e-8), ...
        'Nonuniform sample grid: %s', files(f).name);
    clear PLLDirect PLLDelayed
    direct = zeros(count, 5);
    delayed = zeros(count, 5);
    for k = 1:count
        [direct(k,1),direct(k,2),direct(k,3),direct(k,4),direct(k,5)] = ...
            PLLDirect(theta(k), 0.005);
        delayedTheta = theta(max(1, k-1));
        [delayed(k,1),delayed(k,2),delayed(k,3),delayed(k,4),delayed(k,5)] = ...
            PLLDelayed(delayedTheta, 0.005);
    end
    archived = [input.Phase_rad, input.Frequency_rad_s, input.Valid, ...
        input.Amplitude_rad, input.AcquisitionElapsed_s];
    firstPathDifference = first_index(any(direct ~= delayed, 2));
    for variant = 1:2
        if variant == 1
            observed = direct;
            label = 'direct';
        else
            observed = delayed;
            label = 'delayed_counterfactual';
        end
        bothValid = logical(observed(:,3)) & logical(archived(:,3));
        phase = atan2(sin(observed(:,1) - archived(:,1)), ...
            cos(observed(:,1) - archived(:,1)));
        row.dataset = files(f).name;
        row.variant = label;
        row.samples = count;
        row.first_path_difference_zero_based = firstPathDifference;
        row.first_archived_valid_zero_based = first_index(logical(archived(:,3)));
        row.first_replay_valid_zero_based = first_index(logical(observed(:,3)));
        row.validity_mismatches = nnz(observed(:,3) ~= archived(:,3));
        row.first_validity_mismatch_zero_based = ...
            first_index(observed(:,3) ~= archived(:,3));
        row.first_value_difference_zero_based = ...
            first_index(any(abs(observed - archived) > 1e-12, 2));
        row.phase_rmse_rad = rms_or_nan(phase(bothValid));
        row.phase_max_abs_rad = max_or_nan(abs(phase(bothValid)));
        row.frequency_rmse_rad_s = rms_or_nan(observed(bothValid,2) - archived(bothValid,2));
        row.frequency_max_abs_rad_s = max_or_nan(abs(observed(bothValid,2) - archived(bothValid,2)));
        row.amplitude_rmse_rad = rms_or_nan(observed(bothValid,4) - archived(bothValid,4));
        row.amplitude_max_abs_rad = max_or_nan(abs(observed(bothValid,4) - archived(bothValid,4)));
        if isempty(results)
            results = row;
        else
            results(end+1) = row; %#ok<AGROW>
        end
    end
end
writetable(struct2table(results), outputFile);
fprintf('PLL_ARCHIVE_COMPARISON=%s DATASETS=%d\n', outputFile, numel(files));
end

function value = first_index(mask)
index = find(mask, 1, 'first');
if isempty(index)
    value = -1;
else
    value = index - 1;
end
end

function value = rms_or_nan(values)
if isempty(values)
    value = NaN;
else
    value = sqrt(mean(values.^2));
end
end

function value = max_or_nan(values)
if isempty(values)
    value = NaN;
else
    value = max(values);
end
end
